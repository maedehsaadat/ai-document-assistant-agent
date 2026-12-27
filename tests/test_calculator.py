from app.agent import safe_calculate


def test_basic_calculation():
    assert safe_calculate("1250 / 5") == 250


def test_parentheses_and_power():
    assert safe_calculate("(10 + 2) ** 2") == 144


def test_reject_unsafe_expression():
    try:
        safe_calculate("__import__('os').system('echo bad')")
    except Exception:
        assert True
    else:
        assert False, "Unsafe expression should have been rejected."
