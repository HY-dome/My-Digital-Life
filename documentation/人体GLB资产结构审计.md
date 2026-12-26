# 人体 GLB 资产结构审计

仓库包含一个不依赖第三方库的 glTF 2.0 二进制资产结构审计工具。它是模型复制到浏览器应用前的入口检查，不替代浏览器渲染、人工视觉检查、骨架重定向测试或资产许可证审查。

## 运行方式

在仓库根目录使用 Python 3.10 或更新版本：

```bash
python tools/audit_human_glb.py path/to/candidate.glb --min-joints 100 --json-out glb-audit.json
```

若候选模型必须包含动画和面部形态目标：

```bash
python tools/audit_human_glb.py path/to/candidate-motion.glb \
  --min-joints 100 --require-animation --require-morph-targets \
  --json-out glb-motion-audit.json
```

只有容器有效且所有请求的结构检查通过时，进程才返回 0。检查失败返回 1，并在 JSON 报告中保留失败项。

从仓库根目录运行回归测试：

```bash
python -m unittest discover -s tools/tests -p "test_*.py" -v
```

同一测试集由 GitHub Actions 的 `human-asset-audit` 作业在推送到 main 或 develop 时执行。

## 检查项目

- GLB 魔数、版本、声明容器长度、数据块边界和 JSON 载荷。
- glTF 资产版本 2.0。
- 每个 Skin 的数量和关节数量。
- 网格数量和最大形态目标数量。
- 动画数量及名称。
- 场景/节点数量和声明扩展。
- 节点、网格和 Skin 索引；关节唯一性；骨架祖先关系；逆绑定访问器类型/数量。
- 节点层级完整性（无循环、重复子节点或多父节点）及有效场景根。
- 图元属性/索引/材质及形态目标访问器引用。
- 动画采样器/通道引用、目标节点和插值值。
- 访问器与 BufferView 引用、字节范围边界，以及 GLB BIN 数据块存在性/长度一致性。

## 结构引用校验

审计器会在报告资产结构有效前拒绝无效交叉引用，包括 Skin 关节和祖先、蒙皮节点的网格/Skin 链接、节点图循环和多父节点、场景根、图元访问器、形态目标访问器、动画采样器/通道目标，以及访问器/BufferView 链接。

这些检查验证索引及基本类型/数量关系；不会解码每个访问器的全部载荷，也不能证明顶点权重、几何形状、动画时间或形变正确。

## MHR 资产入口配置

对于 MHR 导出，可先使用最小关节数 100 作为粗略回归门槛，再检查报告中是否符合预期的 127 关节骨架和面部形态目标。静止姿态导出不应强制要求包含动画；命名动作片段属于独立导出，必须单独测试。

审计器不能证明文件确实包含正确人体解剖结构、静止姿态正确、单位为米/Y 轴向上、动作自然或许可证允许再分发。