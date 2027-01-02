import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.ai.mhr_execution_authorization import (
    MhrExecutionAuthorizationError,
    require_mhr_execution_credential,
)
from app.database import Base
from app.models import (
    BodyRigRecord,
    LifeRecord,
    SimulationSessionRecord,
    UserRecord,
    WorldObjectRecord,
)


@pytest.fixture
def db_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        session.add(UserRecord(
            user_id="owner", username="owner", password_hash="fixture", is_active=True
        ))
        session.flush()
        session.add(LifeRecord(entity_id="life-1", owner_user_id="owner"))
        session.flush()
        session.add(SimulationSessionRecord(
            simulation_id="sim-1", entity_id="life-1", scene_name="fixture",
            status="running", seed=1, world_state={},
        ))
        session.flush()
        session.add(WorldObjectRecord(
            object_id="object-1", simulation_id="sim-1", entity_id="life-1",
            kind="agent", name="fixture", properties={}, position={},
        ))
        session.flush()
        yield session
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def add_rig(db_session, rig_format):
    rig = BodyRigRecord(
        rig_id="rig-1", simulation_id="sim-1", entity_id="life-1",
        object_id="object-1", rig_format=rig_format, joint_count=1,
        hierarchy=[{"name": "root", "parent": None}],
        rest_pose=[{"position": [0, 0, 0], "quaternion": [0, 0, 0, 1]}],
        joint_limits={},
    )
    db_session.add(rig)
    db_session.commit()
    return rig


def test_mhr_converted_rig_fails_closed_without_server_signed_credential(db_session):
    add_rig(db_session, "mhr_global_converted_v1")
    with pytest.raises(MhrExecutionAuthorizationError, match="签名映射凭证"):
        require_mhr_execution_credential(
            db_session, entity_id="life-1", rig_id="rig-1"
        )


def test_generic_sandbox_rig_is_not_blocked_by_mhr_credential_gate(db_session):
    add_rig(db_session, "generic_local_v1")
    assert require_mhr_execution_credential(
        db_session, entity_id="life-1", rig_id="rig-1"
    ) is None


def test_unknown_rig_fails_closed(db_session):
    with pytest.raises(MhrExecutionAuthorizationError):
        require_mhr_execution_credential(
            db_session, entity_id="life-1", rig_id="missing-rig"
        )
