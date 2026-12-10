"""multipart 본문을 받는 대로 작업 폴더에 쓴다. 시스템 임시 폴더를 거치지 않고, 한도를 넘으면 바로 멈춘다."""
from pathlib import Path

from python_multipart.exceptions import MultipartParseError
from python_multipart.multipart import MultipartParser, parse_options_header
from starlette.requests import Request

from apps.analysis.domain.errors import InvalidSource, LimitExceeded
from apps.analysis.domain.limits import MB

_NOT_ZIP = "zip 파일을 file 항목으로 올려 주세요."
_OVERHEAD = 64 * 1024  # 경계선과 헤더 몫


async def receive_zip(request: Request, destination: Path, max_bytes: int) -> str:
    """저장하고 파일 이름을 돌려준다."""
    too_big = LimitExceeded(f"zip이 {max_bytes // MB}MB를 넘습니다. node_modules를 빼고 다시 압축해 주세요.")
    content_type, options = parse_options_header(request.headers.get("content-type", ""))
    if content_type != b"multipart/form-data" or b"boundary" not in options:
        raise InvalidSource(_NOT_ZIP)

    header_name, header_value = bytearray(), bytearray()
    headers: dict[bytes, bytes] = {}
    state = {"wanted": False, "name": "", "size": 0, "done": False}
    received = 0

    with destination.open("wb") as file:

        def on_part_begin() -> None:
            headers.clear()
            state["wanted"] = False

        def on_header_field(data: bytes, start: int, end: int) -> None:
            header_name.extend(data[start:end])

        def on_header_value(data: bytes, start: int, end: int) -> None:
            header_value.extend(data[start:end])

        def on_header_end() -> None:
            headers[bytes(header_name).lower()] = bytes(header_value)
            header_name.clear()
            header_value.clear()

        def on_headers_finished() -> None:
            _, disposition = parse_options_header(headers.get(b"content-disposition", b""))
            if disposition.get(b"name") == b"file" and b"filename" in disposition and not state["done"]:
                state["wanted"] = True
                state["name"] = disposition[b"filename"].decode("utf-8", "replace")

        def on_part_data(data: bytes, start: int, end: int) -> None:
            if state["wanted"]:
                state["size"] += end - start
                if state["size"] > max_bytes:
                    raise too_big
                file.write(data[start:end])

        def on_part_end() -> None:
            if state["wanted"]:
                state["done"] = True
                state["wanted"] = False

        parser = MultipartParser(
            options[b"boundary"],
            {
                "on_part_begin": on_part_begin,
                "on_header_field": on_header_field,
                "on_header_value": on_header_value,
                "on_header_end": on_header_end,
                "on_headers_finished": on_headers_finished,
                "on_part_data": on_part_data,
                "on_part_end": on_part_end,
            },
        )
        try:
            async for chunk in request.stream():
                received += len(chunk)
                if received > max_bytes + _OVERHEAD:
                    raise too_big
                parser.write(chunk)
            parser.finalize()
        except MultipartParseError as error:
            raise InvalidSource(_NOT_ZIP) from error

    if not state["done"]:
        raise InvalidSource(_NOT_ZIP)
    return str(state["name"]).replace("\\", "/").rsplit("/", 1)[-1][:200]
