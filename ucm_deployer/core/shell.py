# -*- coding: utf-8 -*-
"""远端 shell 命令的引号与续行处理。"""
from __future__ import annotations

import re

_SAFE = re.compile(r"^[A-Za-z0-9_./:=,@%+~-]+$")


def shq(s: str) -> str:
    """安全字符串原样返回；否则单引号包裹（内嵌单引号转义为 '\\''）。"""
    s = str(s)
    if _SAFE.match(s) and not s.startswith("-"):
        return s
    return "'" + s.replace("'", "'\\''") + "'"


_LINE_CONT = re.compile(r"\\\s*\r?\n")


def flatten_command(cmd: str) -> str:
    """把多行带续行符的命令压成单行（空白折叠成单空格）。

    续行符兼容行尾「\\ 空白 + 换行」的格式（从日志复制的命令常见）。
    """
    one = _LINE_CONT.sub(" ", cmd)
    one = re.sub(r"\s+", " ", one)
    return one.strip()


_ERE_META = set(r"\^$.[]|()*+?{}")


def _ere_escape(s: str) -> str:
    """转义扩展正则表达式（ERE）元字符，用于构造 sed 匹配片段。"""
    return "".join("\\" + ch if ch in _ERE_META else ch for ch in s)


def fstab_mount_script(entry: str, mountpoint: str) -> str:
    """生成「写入 /etc/fstab 并立即挂载」的幂等脚本。

    流程：备份 fstab → 按挂载点查重（先删旧条目再追加）→ heredoc 追加
    条目 → findmnt 语法校验（提示性）→ 未挂载时按 fstab 条目执行
    ``mount <挂载点>``（立即生效）→ mountpoint 复验。任一失败
    （set -e + trap ERR）自动恢复备份并以非零退出——**挂载失败时
    fstab 同样被回滚**，等效于「失败不写入」。

    entry 为完整 fstab 行（含 _netdev/nofail 等防护选项），mountpoint
    为本地挂载目录（= 条目的挂载点字段）。
    """
    d = shq(mountpoint)
    pattern = "[[:space:]]" + _ere_escape(mountpoint) + r"([[:space:]]|$)"
    return (
        "set -e\n"
        "FSTAB=/etc/fstab\n"
        f"DIR={d}\n"
        'BAK="/etc/fstab.bak.ucm-$(date +%Y%m%d%H%M%S)"\n'
        'cp -p "$FSTAB" "$BAK"\n'
        "rollback() { cp -p \"$BAK\" \"$FSTAB\"; "
        "echo \"[fstab] 操作失败，已回滚（备份保留: $BAK）\"; }\n"
        "trap rollback ERR\n"
        f"sed -E -i '\\#{pattern}#d' \"$FSTAB\"\n"
        'if [ -n "$(tail -c 1 "$FSTAB")" ]; then echo >> "$FSTAB"; fi\n'
        "cat >> \"$FSTAB\" <<'UCM_FSTAB_EOF'\n"
        f"{entry}\n"
        "UCM_FSTAB_EOF\n"
        "if command -v findmnt >/dev/null 2>&1; then\n"
        "    TMPF=$(mktemp)\n"
        f'    grep -F "{entry}" "$FSTAB" > "$TMPF" || true\n'
        '    findmnt --verify --fstab --tab-file "$TMPF" || '
        'echo "[fstab] 警告: findmnt 校验未通过，请人工复核 /etc/fstab"\n'
        '    rm -f "$TMPF"\n'
        "fi\n"
        'if ! mountpoint -q "$DIR"; then\n'
        '    echo "[fstab] 按 fstab 条目挂载 $DIR ..."\n'
        '    mount "$DIR"\n'
        "fi\n"
        'mountpoint -q "$DIR"\n'
        "trap - ERR\n"
        'echo "[fstab] 已写入 /etc/fstab 并挂载生效（备份: $BAK）；'
        '节点重启后自动挂载"\n'
    )
