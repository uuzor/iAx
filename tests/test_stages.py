from pas_common.stages import ORDER, Stage, can_transition, next_stage


def test_forward_transitions_allowed():
    for cur, nxt in zip(ORDER, ORDER[1:]):
        assert can_transition(cur, nxt)


def test_skips_rejected():
    assert not can_transition(Stage.PLAN, Stage.FETCH)
    assert not can_transition(Stage.SEARCH, Stage.DONE)


def test_failed_from_any_active_stage():
    for stage in ORDER[:-1]:
        assert can_transition(stage, Stage.FAILED)


def test_done_is_terminal():
    for stage in Stage:
        assert not can_transition(Stage.DONE, stage)


def test_failed_can_resume():
    assert can_transition(Stage.FAILED, Stage.FETCH)


def test_next_stage():
    assert next_stage(Stage.PLAN) is Stage.SEARCH
    assert next_stage(Stage.DONE) is None
    assert next_stage(Stage.FAILED) is None
