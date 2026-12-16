"""메일 템플릿. 이름 → (제목, 본문) 을 만드는 함수입니다. 본문은 텍스트와 HTML 두 가지를 만듭니다.

서비스 메일 양식은 이 파일에 넣지 않고 register_template()로 등록합니다.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from html import escape
from typing import Any

APP_NAME = "와치냥"


@dataclass(frozen=True)
class Rendered:
    subject: str
    text: str
    html: str


def _html(paragraphs: list[str]) -> str:
    body = "".join(f"<p>{p}</p>" for p in paragraphs)
    return f'<!doctype html><html lang="ko"><body style="font-family:sans-serif">{body}</body></html>'


def _email_code(data: dict[str, Any]) -> Rendered:
    code, minutes = str(data["code"]), int(data["expire_minutes"])
    return Rendered(
        subject=f"[{APP_NAME}] 이메일 인증번호",
        text=(
            f"인증번호: {code}\n\n"
            f"{minutes}분 안에 가입 화면에 입력해 주세요.\n"
            "본인이 요청하지 않았다면 이 메일을 무시하세요."
        ),
        html=_html(
            [
                f"인증번호: <strong style=\"font-size:20px\">{escape(code)}</strong>",
                f"{minutes}분 안에 가입 화면에 입력해 주세요.",
                "본인이 요청하지 않았다면 이 메일을 무시하세요.",
            ]
        ),
    )


def _password_reset(data: dict[str, Any]) -> Rendered:
    name, link, minutes = str(data["name"]), str(data["link"]), int(data["expire_minutes"])
    return Rendered(
        subject=f"[{APP_NAME}] 비밀번호 재설정 안내",
        text=(
            f"{name}님, 아래 링크에서 새 비밀번호를 설정해 주세요.\n\n{link}\n\n"
            f"링크는 {minutes}분 동안 한 번만 쓸 수 있습니다.\n"
            "본인이 요청하지 않았다면 이 메일을 무시하세요. 비밀번호는 바뀌지 않습니다."
        ),
        html=_html(
            [
                f"{escape(name)}님, 아래 링크에서 새 비밀번호를 설정해 주세요.",
                f'<a href="{escape(link)}">비밀번호 재설정하기</a>',
                f"링크는 {minutes}분 동안 한 번만 쓸 수 있습니다.",
                "본인이 요청하지 않았다면 이 메일을 무시하세요. 비밀번호는 바뀌지 않습니다.",
            ]
        ),
    )


def _login_id(data: dict[str, Any]) -> Rendered:
    name, login_id, link = str(data["name"]), str(data["login_id"]), str(data["login_link"])
    lines = [f"{name}님의 아이디는 {login_id} 입니다."]
    if not data.get("has_password", True):
        lines.append("이 계정은 소셜 로그인으로 가입해 비밀번호가 없습니다. 비밀번호 찾기로 비밀번호를 만들면 아이디로도 로그인할 수 있습니다.")
    lines.append("본인이 요청하지 않았다면 이 메일을 무시하세요. 계정에는 아무 변화가 없습니다.")
    return Rendered(
        subject=f"[{APP_NAME}] 아이디 안내",
        text="\n\n".join([*lines[:1], link, *lines[1:]]),
        html=_html(
            [
                f"{escape(name)}님의 아이디는 <strong style=\"font-size:18px\">{escape(login_id)}</strong> 입니다.",
                f'<a href="{escape(link)}">로그인하러 가기</a>',
                *[escape(line) for line in lines[1:]],
            ]
        ),
    )


Builder = Callable[[dict[str, Any]], Rendered]

TEMPLATES: dict[str, Builder] = {
    "email_code": _email_code,
    "password_reset": _password_reset,
    "login_id": _login_id,
}

_NAME_PATTERN = re.compile(r"[a-z][a-z0-9_]{0,63}")


def register_template(name: str, builder: Builder) -> None:
    """서비스가 자기 메일 양식을 등록합니다. 킷은 서비스 양식의 내용을 모릅니다.

    이름은 영문 소문자로 시작하고 소문자·숫자·_만 씁니다. 서비스 접두어를 붙여 주세요 (예: svc_invite).
    같은 이름이 이미 있으면(킷 기본 양식 포함) ValueError를 던져 서로 덮어쓰지 않게 합니다.
    앱 시작 때(서비스 모듈을 import 할 때) 한 번 부릅니다.
    """
    if not _NAME_PATTERN.fullmatch(name):
        raise ValueError(f"메일 템플릿 이름 형식이 맞지 않습니다: {name!r}")
    if name in TEMPLATES:
        raise ValueError(f"이미 등록된 메일 템플릿입니다: {name}")
    TEMPLATES[name] = builder


def render(template: str, data: dict[str, Any]) -> Rendered:
    try:
        builder = TEMPLATES[template]
    except KeyError:
        raise ValueError(f"없는 메일 템플릿입니다: {template}") from None
    return builder(data)
