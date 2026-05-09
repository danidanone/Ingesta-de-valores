from piperline.core.result import Ok, Err, is_ok, is_err, map_result, map_err


def test_ok_err_helpers() -> None:
    ok = Ok(123)
    err = Err("boom", source="unit")

    assert is_ok(ok)
    assert not is_ok(err)
    assert is_err(err)
    assert not is_err(ok)


def test_map_result_and_err() -> None:
    ok = Ok(2)
    err = Err(ValueError("bad"), source="unit")

    mapped = map_result(ok, lambda x: x * 3)
    assert isinstance(mapped, Ok)
    assert mapped.value == 6

    mapped_err = map_err(err, lambda e: RuntimeError(str(e)))
    assert isinstance(mapped_err, Err)
    assert isinstance(mapped_err.error, RuntimeError)
