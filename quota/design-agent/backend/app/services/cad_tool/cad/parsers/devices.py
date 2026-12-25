"""设备清单解析：从「配置」自由文本抽取端口形态、光模块、电源模块。"""
from __future__ import annotations

import re
from pathlib import Path

import openpyxl

from ..models import DeviceType, OpticalModule, PortSpec

SPEED_ORDER = {"GE": 1, "10GE": 10, "25GE": 25, "40GE": 40, "50GE": 50, "100GE": 100, "200GE": 200, "400GE": 400, "800GE": 800}

# 端口形态：14*10GE（单模10km） / 48*25GE SFP+端口 / 4*25GE（多模） / 48*GE 电口
PORT_RE = re.compile(
    r"(\d+)\s*\*\s*(GE|10GE|25GE|40GE|50GE|100GE|200GE|400GE|800GE)\s*"
    r"(?:SFP\+|SFP28|QSFP28|QSFP\+|QSFP)?\s*"
    r"(端口|电口|光口)?"
    r"(?:[（(]\s*(单模|多模)?\s*([\d.]+)?\s*(?:km)?\s*[）)])?",
)
# 16个10GE端口 / 2个千兆电口（板载） / 6个25Gb光口
PORT_CN_RE = re.compile(
    r"(\d+)\s*个\s*(千兆|万兆)?\s*(\d+)?\s*(Gb|GE)?\s*(10GE|25GE|100GE)?\s*(电口|光口|端口)"
)
# 4块双口10/25GbE类型局域网接口网卡 / 3个25GE双端口网卡 / 1张25GE双端口网卡
NIC_RE = re.compile(
    r"(\d+)\s*(?:块|个|张)\s*(?:双口|双端口|(\d+)端口|(\d+)口)?\s*"
    r"(?:(\d+)\s*/\s*(\d+)\s*(?:GbE|GE|Gb)\s*(?:类型局域网接口网卡|网卡)?|"
    r"(\d+)\s*(GE|10GE|25GE|100GE)\s*(?:双端口|双口)?\s*网卡)"
)
POWER_RE = re.compile(r"(\d+)\s*个\s*(?:铂金|白金|冗余)?\s*电源模块")
POWER_REDUNDANT_RE = re.compile(r"冗余电源\s*[（(]\s*(\d+)\s*路")

MODULE_RE = re.compile(r"(\d+)\s*\*\s*(10GE|25GE|40GE|50GE|100GE|200GE|400GE|800GE)\s*[（(]\s*(单模|多模)\s*([\d.]*)\s*(?:km)?\s*[）)]")

NETWORK_KEYWORDS = ("交换机", "防火墙", "路由器", "负载均衡")


def _media_of(text_media: str, port_hint: str, speed: str) -> str:
    if text_media == "单模":
        return "单模"
    if text_media == "多模":
        return "多模"
    if port_hint == "电口":
        return "电口"
    if port_hint == "光口":
        return "多模" if speed in ("25GE", "40GE") else "单模"
    if speed == "GE":
        return "电口"
    return "未知"


def _package_of(speed: str, port_type: str) -> str:
    if port_type == "电口":
        return "RJ45"
    return {
        "GE": "SFP", "10GE": "SFP+", "25GE": "SFP28", "40GE": "QSFP+",
        "50GE": "SFP56", "100GE": "QSFP28", "200GE": "QSFP56",
        "400GE": "QSFP-DD", "800GE": "OSFP",
    }.get(speed, "SFP+")


def parse_ports(config: str) -> list[PortSpec]:
    """优先解析「N*速率」形态；没有则退回「N个…端口」口径。"""
    ports: list[PortSpec] = []
    # 只看端口描述段，排除「实配光模块」之后的模块清单
    head = config.split("实配光模块")[0]
    for m in PORT_RE.finditer(head):
        count, speed, hint, media, dist = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)
        port_type = "电口" if (hint == "电口" or (speed == "GE" and media is None and "电口" in head)) else "光口"
        ports.append(
            PortSpec(
                speed=speed,
                port_type=port_type,
                package=_package_of(speed, port_type),
                media=_media_of(media or "", hint or "", speed),
                count=int(count),
            )
        )
    if not ports:
        for m in PORT_CN_RE.finditer(head):
            count, thousand, num, gb, speed10, kind = m.groups()
            if speed10:
                speed = speed10
            elif num and gb in ("Gb", "GE"):
                speed = f"{num}GE"
            elif thousand == "万兆":
                speed = "10GE"
            else:
                speed = "GE"
            port_type = "电口" if kind == "电口" else "光口"
            ports.append(
                PortSpec(
                    speed=speed,
                    port_type=port_type,
                    package=_package_of(speed, port_type),
                    media=_media_of("", kind, speed),
                    count=int(count),
                )
            )
    return ports


def parse_modules(config: str) -> list[OpticalModule]:
    """解析**实配光模块**（选配，与端口规格分开）。

    三种写法：
      1. 「实配光模块：18*25GE（多模），4*100GE（单模10km）」——前半段是端口规格
      2. 「14*10GE（单模10km），4*25GE（多模）,6*100GE（单模10km）」——**全段都是模块**
         （没有「端口 / 电口 / 光口」字样，说明只写了选配模块，端口规格由型号规格库补足）
      3. 「48*GE 电口+4*10GE 光口…，满配10GE光模块」——满配：声明的光口全部配模块
    """
    if "实配光模块" in config:
        tail = config.split("实配光模块", 1)[1]
        return _scan_modules(tail)
    if "满配" in config:
        # 满配：按配置声明的光口数量配满模块
        return [
            OpticalModule(
                speed=s.speed,
                media=s.media if s.media in ("单模", "多模") else "单模",
                count=s.count,
                package=s.package,
            )
            for s in parse_ports(config)
            if s.port_type == "光口"
        ]
    head = re.split(r"冗余电源|电源", config)[0]
    if re.search(r"(端口|电口|光口)", head):
        return []  # 只写了端口规格，未声明实配模块
    return _scan_modules(head)


def _scan_modules(text: str) -> list[OpticalModule]:
    out: list[OpticalModule] = []
    for m in MODULE_RE.finditer(text):
        count, speed, media, dist = m.group(1), m.group(2), m.group(3), m.group(4)
        out.append(
            OpticalModule(
                speed=speed,
                media=media,
                count=int(count),
                package=_package_of(speed, "光口"),
                max_distance_m=int(float(dist) * 1000) if dist else None,
            )
        )
    return out


def parse_power(config: str) -> tuple[int, str]:
    m = POWER_RE.search(config)
    if m:
        return int(m.group(1)), "input"
    m = POWER_REDUNDANT_RE.search(config)
    if m:
        return int(m.group(1)), "input"
    return 0, "default_assumption_needs_verification"


def parse_device_list(path: str | Path) -> list[DeviceType]:
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb["设备清单"]
    devices: list[DeviceType] = []
    current_class = "terminal"
    for r in range(1, ws.max_row + 1):
        name = ws.cell(r, 3).value
        if name is None:
            group = ws.cell(r, 1).value
            if group and isinstance(group, str) and "设备" in group:
                current_class = "network" if "网络" in group else "terminal"
            continue
        if str(name).strip() in ("设备名称", "序号"):
            continue
        try:
            seq = int(ws.cell(r, 1).value)
        except (TypeError, ValueError):
            continue
        config = str(ws.cell(r, 8).value or "")
        power, power_src = parse_power(config)
        if power_src == "default_assumption_needs_verification":
            power = 2  # 缺省 2 个（v3.6 口径 5：运行时优先按型号档案 power_modules_default=槽位数覆写）
        is_network = current_class == "network" or any(k in str(name) for k in NETWORK_KEYWORDS)
        dt = DeviceType(
            seq=seq,
            name=str(name).strip(),
            vendor=str(ws.cell(r, 4).value or "").strip(),
            model=str(ws.cell(r, 5).value or "").strip(),
            unit=str(ws.cell(r, 6).value or "台").strip(),
            qty=int(ws.cell(r, 7).value or 0),
            config_text=config,
            ports=parse_ports(config),
            modules=parse_modules(config),
            power_modules=power,
            power_module_source=power_src,  # type: ignore[arg-type]
            is_network=is_network,
            device_class="network" if is_network else "terminal",
        )
        if power_src != "input":
            dt.notes.append("电源模块数量待核实（缺省按电源槽位数，无型号档案时按 2 个）")
        devices.append(dt)
    return devices


ROOM_RE = re.compile(r"([\u4e00-\u9fa5A-Za-z0-9（）()]{1,24}机房)")


def detect_room(path: str | Path) -> tuple[str, str]:
    """从输入表里识别机房名称，返回 (机房名, 来源)。

    输入材料（设备清单 / 机架正视 / 组网描述）里通常**不写机房名称**——
    机架正视只有机柜号（如 04-11），此时返回 ("", "待确认")，由用户在前端填写，
    不拿真表示例值顶替。
    """
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception:
        return "", "待确认"
    for ws in wb.worksheets:
        for r in range(1, min(ws.max_row, 4) + 1):
            for c in range(1, min(ws.max_column, 12) + 1):
                v = ws.cell(r, c).value
                if isinstance(v, str) and "机房" in v:
                    m = ROOM_RE.search(v.replace("\n", "").replace("\r", ""))
                    if m:
                        return m.group(1).strip(), "input"
    return "", "待确认"


def parse_cabinets(path: str | Path) -> dict[str, str]:
    """从「机架正视」读出 设备名 → 机柜号。列带表头在 R2（如 04-11）。"""
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb["机架正视 "] if "机架正视 " in wb.sheetnames else wb["机架正视"]
    band_header: dict[int, str] = {}
    for c in range(1, ws.max_column + 1):
        v = ws.cell(2, c).value
        if v and re.fullmatch(r"\d{2}-\d{2}", str(v).strip()):
            band_header[c] = str(v).strip()
    out: dict[str, str] = {}
    name_re = re.compile(r"^\s*([\u4e00-\u9fa5A-Za-z（）()]+?)\s*-\s*(\d+)\s*[\n\r/]")
    for c, cab in band_header.items():
        for r in range(3, ws.max_row + 1):
            v = ws.cell(r, c).value
            if not v:
                continue
            m = name_re.match(str(v).replace("\r", "\n"))
            if m:
                out.setdefault(f"{m.group(1).strip()}-{m.group(2)}", cab)
    return out


def instantiate(device_types: list[DeviceType], cabinets: dict[str, str], room: str) -> list:
    """展开为实例：设备类型 × 编号。服务器等终端设备也展开，但只作对端。"""
    from ..models import DeviceInstance

    out: list[DeviceInstance] = []
    for dt in device_types:
        model = re.sub(r"^(H3C|HUAWEI|华为)\s+", "", dt.model).strip()
        full_model = model if dt.vendor and dt.vendor in model else f"{dt.vendor}{model}"
        for i in range(1, dt.qty + 1):
            name = f"{dt.name}-{i}"
            out.append(
                DeviceInstance(
                    type_name=dt.name,
                    index=i,
                    name=name,
                    vendor=dt.vendor,
                    model=full_model,
                    cabinet=cabinets.get(name, ""),
                    room=room,
                    is_network=dt.is_network,
                )
            )
    return out
