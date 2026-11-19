from harness.run_mid_test import DEFAULT_MAX_TASKS, clarification_for


def test_mid_test_uses_a_small_task_closure():
    assert DEFAULT_MAX_TASKS == 3


def test_dashboard_clarification_uses_existing_room_system_assumptions():
    answer = clarification_for(
        "Extend the meeting room booking system with an interactive dashboard "
        "for a selected date range."
    )
    assert "same booking rules and records" in answer
    assert "dashboard" in answer
    assert "build a simple local browser-accessible" not in answer
