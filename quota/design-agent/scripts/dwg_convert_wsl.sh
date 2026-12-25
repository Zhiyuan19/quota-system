#!/usr/bin/env bash
# DWG → DXF 转换包装（LibreDWG dwg2dxf）。
#
# 用法：dwg_convert_wsl.sh <in.dwg> <out.dxf>
# - 供 Windows 侧后端经 `wsl.exe -- <本脚本> {in} {out}` 调用；
#   传入的 Windows 路径（C:\... 或 \\wsl.localhost\...）会被自动转成 WSL 内路径。
# - 也可直接在 WSL/Linux 里调用（已是 POSIX 路径时原样使用）。
set -u

if [ "$#" -lt 2 ]; then
  echo "usage: $0 <in.dwg> <out.dxf>" >&2
  exit 2
fi

IN="$1"
OUT="$2"

to_posix() {
  case "$1" in
    [A-Za-z]:[\\/]*)
      if command -v wslpath >/dev/null 2>&1; then
        wslpath -u "$1"
      else
        printf '%s' "$1" | sed -e 's|\\|/|g' -e 's|^\([A-Za-z]\):|/mnt/\L\1|'
      fi
      ;;
    \\\\[wW][sS][lL].*)
      printf '%s' "$1" | sed -e 's|\\|/|g' -e 's|^//wsl[^/]*/[^/]*|/|'
      ;;
    *)
      printf '%s' "$1"
      ;;
  esac
}

IN_P="$(to_posix "$IN")"
OUT_P="$(to_posix "$OUT")"

# 转换器优先级：显式 DWGDXF_BIN > ~/.local/bin/dwg2dxf > PATH > 常见安装位置
BIN="${DWGDXF_BIN:-}"
if [ -z "$BIN" ] || [ ! -x "$BIN" ]; then
  for c in "$HOME/.local/bin/dwg2dxf" /usr/local/bin/dwg2dxf /usr/bin/dwg2dxf /opt/libredwg/bin/dwg2dxf /opt/design-agent-tools/bin/dwg2dxf; do
    if [ -x "$c" ]; then BIN="$c"; break; fi
  done
fi
if [ -z "$BIN" ] || [ ! -x "$BIN" ]; then
  BIN="$(command -v dwg2dxf 2>/dev/null || true)"
fi
if [ -z "$BIN" ]; then
  echo "dwg2dxf not found (install LibreDWG or set DWGDXF_BIN)" >&2
  exit 127
fi

mkdir -p "$(dirname "$OUT_P")" 2>/dev/null || true

# 先按源版本输出（保留 MTEXT/属性等全部实体）；LibreDWG 偶尔会漏写结尾 EOF，
# 缺 EOF 时补一个（后端 ezdxf recover 可读）。转换失败再退回 r2000（该版本会丢 MTEXT，仅作兜底）。
"$BIN" -y -o "$OUT_P" "$IN_P" >/dev/null 2>&1 || "$BIN" -y --as r2000 -o "$OUT_P" "$IN_P" >/dev/null 2>&1 || exit 1

# 兜底：仍缺 EOF 时补上，避免下游解析器直接失败
if [ -s "$OUT_P" ] && ! tail -c 64 "$OUT_P" | grep -q "EOF"; then
  printf '  0\r\nEOF\r\n' >> "$OUT_P"
fi

[ -s "$OUT_P" ]
