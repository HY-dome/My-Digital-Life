"""服务端 MHR 127 关节映射审核文档结构校验。

此模块只校验结构、引用完整性与数值安全；不推断解剖语义，也不签发执行授权。
"""
import json
import math
import re
from typing import Any


class MhrMappingDocumentValidationError(ValueError):
    """MHR 映射审核文档不符合服务端 schema。"""


_SHA1 = re.compile(r"^[0-9a-fA-F]{40}$")
_SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")


def _fail(message: str) -> None:
    raise MhrMappingDocumentValidationError(message)


def _object(value: Any, field: str) -> dict:
    if not isinstance(value, dict):
        _fail(f"{field} 必须是 JSON 对象")
    return value


def _text(value: Any, field: str, maximum: int = 2048) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        _fail(f"{field} 必须是 1–{maximum} 字符的非空文本")
    return value


def _tuple(value: Any, size: int, field: str) -> list[float]:
    if not isinstance(value, list) or len(value) != size:
        _fail(f"{field} 必须是包含 {size} 个数值的数组")
    if any(isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(item) for item in value):
        _fail(f"{field} 只能包含有限数值")
    return value


def _unit_quaternion(value: Any, field: str) -> None:
    values = _tuple(value, 4, field)
    if abs(math.hypot(*values) - 1.0) > 1e-3:
        _fail(f"{field} 四元数必须归一化")


def _unique(values: list[str], field: str) -> None:
    if len(values) != len(set(values)):
        _fail(f"{field} 存在重复名称")


def _acyclic_parent_map(parents: dict[str, str | None], field: str) -> None:
    states: dict[str, int] = {}

    def visit(name: str) -> None:
        state = states.get(name, 0)
        if state == 1:
            _fail(f"{field} 存在父子循环")
        if state == 2:
            return
        states[name] = 1
        parent = parents[name]
        if parent is not None:
            if parent not in parents:
                _fail(f"{field} 的父级不存在：{parent}")
            visit(parent)
        states[name] = 2

    for name in parents:
        visit(name)


def validate_mhr_mapping_review_document(raw_json: str) -> dict:
    """验证 Web 端 schema_version=1 文档；返回解析后的字典。

    不要求所有源 body 已完成映射，因为未映射项可明确列入
    explicitly_unmapped_bodies；pending/incomplete 文档仍然不能执行。
    """
    if not isinstance(raw_json, str) or not raw_json or len(raw_json.encode("utf-8")) > 1024 * 1024:
        _fail("映射审核文档不能为空且不得超过 1 MiB")

    def reject_constant(value: str):
        raise ValueError(f"禁止非有限 JSON 数值：{value}")

    try:
        document = json.loads(raw_json, parse_constant=reject_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        raise MhrMappingDocumentValidationError("映射审核文档不是严格有效的 JSON") from exc
    _object(document, "文档")
    if document.get("schema_version") != 1 or isinstance(document.get("schema_version"), bool):
        _fail("schema_version 必须为整数 1")

    model = _object(document.get("source_model"), "source_model")
    for key in ("name", "version", "model_file"):
        _text(model.get(key), f"source_model.{key}")
    if not isinstance(model.get("commit"), str) or not _SHA1.fullmatch(model["commit"]):
        _fail("source_model.commit 必须是 40 位 Git SHA")
    if model.get("sha256") is not None and (
        not isinstance(model["sha256"], str) or not _SHA256.fullmatch(model["sha256"])
    ):
        _fail("source_model.sha256 必须为空或 64 位 SHA-256")

    if document.get("source_reference_pose") != "first_exported_keyframe_requires_review":
        _fail("source_reference_pose 类型不受支持")
    if "source_reference_pose_details" in document:
        _object(document["source_reference_pose_details"], "source_reference_pose_details")

    target = _object(document.get("target_rig"), "target_rig")
    if target.get("joint_count") != 127 or isinstance(target.get("joint_count"), bool):
        _fail("target_rig.joint_count 必须为 127")
    joints = target.get("joints")
    if not isinstance(joints, list) or len(joints) != 127:
        _fail("target_rig.joints 必须恰好包含 127 项")
    target_names: list[str] = []
    target_parents: dict[str, str | None] = {}
    for index, raw_joint in enumerate(joints):
        joint = _object(raw_joint, f"target_rig.joints[{index}]")
        if joint.get("index") != index or isinstance(joint.get("index"), bool):
            _fail(f"目标关节 {index} 的 index 必须与数组位置一致")
        name = _text(joint.get("name"), f"target_rig.joints[{index}].name", 256)
        target_names.append(name)
        parent_index = joint.get("parent_index")
        if not isinstance(parent_index, int) or isinstance(parent_index, bool) or parent_index < -1 or parent_index >= 127 or parent_index == index:
            _fail(f"目标关节 {name} 的 parent_index 无效")
        parent_name = joint.get("parent_name")
        expected_parent = None if parent_index == -1 else joints[parent_index].get("name") if isinstance(joints[parent_index], dict) else None
        if parent_name != expected_parent:
            _fail(f"目标关节 {name} 的 parent_name 与 parent_index 不一致")
        target_parents[name] = expected_parent
        _tuple(joint.get("position"), 3, f"目标关节 {name}.position")
        _unit_quaternion(joint.get("quaternion"), f"目标关节 {name}.quaternion")
        scale = _tuple(joint.get("scale"), 3, f"目标关节 {name}.scale")
        if any(component <= 0 for component in scale):
            _fail(f"目标关节 {name}.scale 必须全部大于 0")
    _unique(target_names, "目标 Rig 关节名称")
    if sum(parent is None for parent in target_parents.values()) != 1:
        _fail("目标 Rig 必须且只能有一个根关节")
    _acyclic_parent_map(target_parents, "目标 Rig 层级")

    inventory = document.get("source_body_inventory")
    if not isinstance(inventory, list) or len(inventory) < 2:
        _fail("source_body_inventory 必须包含 world 和至少一个 body")
    source_names: list[str] = []
    source_parents: dict[str, str | None] = {}
    source_joints: list[str] = []
    for index, raw_body in enumerate(inventory):
        body = _object(raw_body, f"source_body_inventory[{index}]")
        name = _text(body.get("bodyName"), f"source_body_inventory[{index}].bodyName", 256)
        source_names.append(name)
        parent = body.get("parentBodyName")
        if parent is not None:
            _text(parent, f"source_body_inventory[{index}].parentBodyName", 256)
        source_parents[name] = parent
        joint_names = body.get("jointNames")
        if not isinstance(joint_names, list) or any(not isinstance(item, str) or not item.strip() for item in joint_names):
            _fail(f"源 body {name}.jointNames 必须是非空名称数组")
        source_joints.extend(joint_names)
        _tuple(body.get("restLocalPositionM"), 3, f"源 body {name}.restLocalPositionM")
        _unit_quaternion(body.get("restLocalQuaternion"), f"源 body {name}.restLocalQuaternion")
        if body.get("disposition") != "pending_manual_review":
            _fail(f"源 body {name} disposition 必须保持 pending_manual_review")
        _text(body.get("review_reason"), f"源 body {name}.review_reason")
    _unique(source_names, "源 body 名称")
    _unique(source_joints, "源 joint 名称")
    if "world" not in source_parents or source_parents["world"] is not None:
        _fail("源 body 清单必须包含根节点 world")
    if sum(parent is None for parent in source_parents.values()) != 1:
        _fail("源 body 层级必须且只能有一个根节点")
    _acyclic_parent_map(source_parents, "源 body 层级")

    mappings = document.get("mappings")
    if not isinstance(mappings, list):
        _fail("mappings 必须是数组")
    unmapped = document.get("explicitly_unmapped_bodies")
    if not isinstance(unmapped, list):
        _fail("explicitly_unmapped_bodies 必须是数组")
    unmapped_names: list[str] = []
    for index, raw_item in enumerate(unmapped):
        item = _object(raw_item, f"explicitly_unmapped_bodies[{index}]")
        unmapped_names.append(_text(item.get("sourceBodyName"), f"未映射项 {index}.sourceBodyName", 256))
        _text(item.get("reason"), f"未映射项 {index}.reason")
    _unique(unmapped_names, "明确未映射 body")
    unknown_unmapped = set(unmapped_names) - set(source_names)
    if unknown_unmapped:
        _fail(f"明确未映射清单包含未知源 body：{sorted(unknown_unmapped)[0]}")

    mapped_sources: list[str] = []
    mapped_targets: list[str] = []
    for index, raw_mapping in enumerate(mappings):
        mapping = _object(raw_mapping, f"mappings[{index}]")
        source = _text(mapping.get("sourceBodyName"), f"映射 {index}.sourceBodyName", 256)
        target_name = _text(mapping.get("targetMhrJointName"), f"映射 {index}.targetMhrJointName", 256)
        if source == "world" or source not in source_parents:
            _fail(f"映射 {index} 引用了未知源 body 或 world")
        if target_name not in target_parents:
            _fail(f"映射 {index} 引用了未知目标 MHR 关节")
        mapped_sources.append(source)
        mapped_targets.append(target_name)
        if mapping.get("sourceParentBodyName") != source_parents[source]:
            _fail(f"映射 {index} 的 sourceParentBodyName 与源层级不一致")
        if mapping.get("targetParentMhrJointName") != target_parents[target_name]:
            _fail(f"映射 {index} 的 targetParentMhrJointName 与目标层级不一致")
        _unit_quaternion(mapping.get("sourceParentToTargetParentBasis"), f"映射 {index}.sourceParentToTargetParentBasis")
        _unit_quaternion(mapping.get("sourceJointToTargetJointBasis"), f"映射 {index}.sourceJointToTargetJointBasis")
        scale = mapping.get("translationScale")
        if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not math.isfinite(scale) or scale < 0:
            _fail(f"映射 {index}.translationScale 必须是有限非负数")
        if not isinstance(mapping.get("allowTranslation"), bool):
            _fail(f"映射 {index}.allowTranslation 必须是布尔值")
        evidence = _object(mapping.get("evidence"), f"映射 {index}.evidence")
        for key in ("sourceName", "sourceVersion", "sourceLocator", "method", "reviewedAt", "reviewer"):
            _text(evidence.get(key), f"映射 {index}.evidence.{key}")
        if evidence.get("status") not in {"verified", "unverified"}:
            _fail(f"映射 {index}.evidence.status 无效")
        if mapping.get("validationStatus") not in {"pending", "passed", "failed"}:
            _fail(f"映射 {index}.validationStatus 无效")
        notes = mapping.get("validationNotes", [])
        if not isinstance(notes, list) or any(not isinstance(note, str) or not note.strip() for note in notes):
            _fail(f"映射 {index}.validationNotes 必须是非空文本数组")

    _unique(mapped_sources, "映射源 body")
    _unique(mapped_targets, "映射目标 MHR 关节")
    if set(mapped_sources) & set(unmapped_names):
        _fail("源 body 不能同时被映射和标记为明确未映射")
    undisposed = set(source_names) - {"world"} - set(mapped_sources) - set(unmapped_names)
    if undisposed:
        _fail(f"源 body 必须映射或明确标记未映射：{sorted(undisposed)[0]}")
    mapping_by_source = {item["sourceBodyName"]: item for item in mappings}
    for mapping in mappings:
        source_parent = mapping["sourceParentBodyName"]
        target_parent = mapping["targetParentMhrJointName"]
        if source_parent == "world":
            if target_parent is None or target_parents.get(target_parent) is not None:
                _fail(f"源 body {mapping['sourceBodyName']} 的目标父级必须是 MHR 根关节")
        else:
            parent_mapping = mapping_by_source.get(source_parent)
            if parent_mapping is None or parent_mapping["targetMhrJointName"] != target_parent:
                _fail(f"源 body {mapping['sourceBodyName']} 的父级映射闭包不成立")

    provenance = _object(document.get("provenance"), "provenance")
    for key in ("mujoco_trajectory_sha256", "mhr_rest_rig_sha256", "mhr_export_report_sha256"):
        digest = provenance.get(key)
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            _fail(f"provenance.{key} 必须是 64 位 SHA-256")
    return document
