from __future__ import annotations

import hashlib
import re
import subprocess
from importlib.util import find_spec
from pathlib import Path

import pytest


EXPECTED_NOTEBOOKS = {
    "notebooks/batch/01_abs_business_data.ipynb",
    "notebooks/batch/02_emissions_and_power_stations.ipynb",
    "notebooks/batch/03_spatial_energy_warehouse.ipynb",
    "notebooks/streaming/04_openelectricity_stream.ipynb",
    "notebooks/streaming/05_interactive_energy_dashboard.ipynb",
}

PUBLIC_BINARY_SUFFIXES = {".png", ".xlsx"}
FORBIDDEN_IDENTITY_DIGESTS = {
    "69fee576a33f12e27f38342521f1c77803451967238f56769723eb4cce0aa2aa",
    "3f2b09f1e5f2a57cd16e1bb29cf017fd1f661f16e032203586e867e7ae392f96",
    "b5f0ab5d5aa07d37fe77230faa4e88ab197ac0222aeb0612599303e676a6d9ca",
    "91e078d652335eab587d43ab5e4364328def02e8456fb152fa7115a6db624133",
}
FORBIDDEN_ACADEMIC_DIGESTS = {
    "18d5f44f8cf91e1f01114cd52f72047fdbf848beb9b7c606890fb8bee7243799",
    "965434eee0b97685e4b58156fec56a1a987d45718e82605dd5f1255ff9cb36a2",
    "c3e01e6363b2518a9a527c0aa8a90528b7907653afff28407b964d68f609ecfa",
    "f7747704f170ad638afb93df1964d0a93ad5d980b46b13783d40a09e4adef7f4",
    "9a4f987e4d0f890127707f192bbad2cfcfa5a04d87eff531f5fc274b8a878061",
    "daf67647b7057546e9b2c9d4cb8844ab845ec46c006014b9dd61e372914a0388",
    "949f565e303edd3e871eb1f12627e380a7a8f53f2e638e1b05d4ab3c31764ec1",
    "b67d60b62905d3799073929e4a98ae2f743ba1d589506e6318bd4bc73daf63be",
    "ed244da53c47b29653adc12d782f71b5acdaca8aa9e3fa65be9352c63e4b5cf7",
    "52c6ce79d300305bbd57bbdc69bce72d84300420d9ed884dbeaa4bb1837a6b78",
    "bcd6101552b3c23e46f998f719694555a271fbfa7fcaa548ed3fdb75c731f1fa",
    "e179c5e6f70f3d85c875c79b51d6966fe8f5a352cf1b1bc72a77b0ad95fbc8a6",
}
NAME_TOKEN = re.compile(r"[A-Za-z][A-Za-z'-]+")
EMAIL_ADDRESS = re.compile(
    r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
    flags=re.IGNORECASE,
)
SECRET_FIELD = re.compile(
    r"(?:PASSWORD|SECRET|API[_-]?KEY|ACCESS[_-]?TOKEN|AUTH[_-]?TOKEN|"
    r"PRIVATE[_-]?KEY)$",
    flags=re.IGNORECASE,
)
CONFIG_ASSIGNMENT = re.compile(r"^\s*([A-Z][A-Z0-9_]*)\s*=\s*(.*?)\s*$")
SAFE_SECRET_PLACEHOLDER = re.compile(
    r"(?:change[-_]?me|replace[-_]?me|placeholder|example(?:[-_].*)?|dummy|"
    r"your[-_].*|<.*>|\$\{.*\})",
    flags=re.IGNORECASE,
)
PERSONAL_HOME_ROOTS = (
    "C:\\Users\\",
    "C:/Users/",
    "/Users/",
    "/home/",
)
PERSONAL_HOME_PATH = re.compile(
    "|".join(
        rf"{re.escape(root)}[A-Za-z0-9._-]+" for root in PERSONAL_HOME_ROOTS
    ),
    flags=re.IGNORECASE,
)


def normalized_phrase_digests(text: str) -> set[str]:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    return {
        hashlib.sha256(
            " ".join(tokens[index : index + width]).encode("utf-8")
        ).hexdigest()
        for width in range(1, 5)
        for index in range(0, len(tokens) - width + 1)
    }


def assert_exact_h2_headings(text: str, headings: tuple[str, ...]) -> None:
    observed = tuple(re.findall(r"^## [^#].*$", text, flags=re.MULTILINE))
    assert observed == headings


def h2_section(text: str, heading: str) -> str:
    start = text.index(f"## {heading}")
    following = text.find("\n## ", start + 1)
    return text[start:] if following == -1 else text[start:following]


def assert_exact_h3_headings(text: str, headings: tuple[str, ...]) -> None:
    observed = tuple(re.findall(r"^### [^#].*$", text, flags=re.MULTILINE))
    assert observed == headings


def test_heading_contract_rejects_duplicate_and_extra_h2_headings() -> None:
    approved = ("## One", "## Two")

    with pytest.raises(AssertionError):
        assert_exact_h2_headings("## One\n## One\n## Two\n", approved)
    with pytest.raises(AssertionError):
        assert_exact_h2_headings("## One\n## Extra\n## Two\n", approved)


def test_portfolio_package_root_uses_the_domain_name() -> None:
    project_root = Path(__file__).resolve().parents[1]

    assert find_spec("australian_energy") is not None


def test_platform_components_use_domain_names() -> None:
    project_root = Path(__file__).resolve().parents[1]
    package = project_root / "src" / "australian_energy"

    assert (package / "batch").is_dir()
    assert (package / "streaming").is_dir()


def test_public_notebooks_use_platform_paths() -> None:
    project_root = Path(__file__).resolve().parents[1]
    observed = {
        path.relative_to(project_root).as_posix()
        for path in (project_root / "notebooks").glob("**/*.ipynb")
        if ".ipynb_checkpoints" not in path.parts
    }

    assert observed == EXPECTED_NOTEBOOKS


def test_streaming_notebook_builders_assign_content_stable_cell_ids() -> None:
    project_root = Path(__file__).resolve().parents[1]
    for relative in (
        "scripts/build_openelectricity_stream_notebook.py",
        "scripts/build_energy_dashboard_notebook.py",
    ):
        source = (project_root / relative).read_text(encoding="utf-8")
        assert "hashlib.sha256" in source
        assert 'cell["id"] = stable_cell_id' in source


def test_public_readme_is_complete_bilingual_and_neutral() -> None:
    project_root = Path(__file__).resolve().parents[1]
    readme = (project_root / "README.md").read_text(encoding="utf-8")
    english_anchor = readme.index('<a id="english"></a>')
    chinese_anchor = readme.index('<a id="中文"></a>')

    assert readme.count('<a id="english"></a>') == 1
    assert readme.count('<a id="中文"></a>') == 1
    assert english_anchor < chinese_anchor
    assert "earlier collaborative academic work" not in readme
    assert "早期协作完成的学术项目" not in readme

    for phrase in (
        "bounded MQTT streaming",
        "materializes seven allowlisted analytical layers",
        "Interactive monitoring",
        "具有有限边界",
        "物化七个白名单分析层",
        "受限能源流式处理",
        "所有有限测试通过",
        "私人增强快照",
        "有限测试套件",
        "协作型学术项目",
    ):
        assert phrase not in readme

    for phrase in (
        "seven named analytical tables",
        "message and round limits",
        "interactive facility map",
        "七张明确允许写入的分析表",
        "消息数量和重放轮数上限",
        "交互式设施地图",
    ):
        assert phrase in readme


def test_public_readme_uses_the_approved_compact_information_architecture() -> None:
    project_root = Path(__file__).resolve().parents[1]
    readme = (project_root / "README.md").read_text(encoding="utf-8")
    english_anchor = readme.index('<a id="english"></a>')
    chinese_anchor = readme.index('<a id="中文"></a>')
    english = readme[english_anchor:chinese_anchor]
    chinese = readme[chinese_anchor:]

    assert_exact_h2_headings(english, (
        "## Key Results",
        "## Contents",
        "## Project Scope and Data",
        "## Platform Design and Implementation",
        "## Outcomes and Interpretation",
        "## Use, Reproduce, and Verify",
        "## Limitations and Reproduction Boundaries",
        "## Further Documentation",
        "## Licensing",
    ))
    assert_exact_h2_headings(chinese, (
        "## 核心成果",
        "## 目录",
        "## 项目范围与数据",
        "## 平台设计与实现",
        "## 成果与解释",
        "## 使用、复现与验证",
        "## 局限性与复现边界",
        "## 扩展文档",
        "## 许可说明",
    ))
    observed_h2 = set(re.findall(r"^## [^#].*$", readme, flags=re.MULTILINE))
    for obsolete in (
        "## Project Background",
        "## Repository Structure",
        "## Local Setup",
        "## Batch Pipeline",
        "## Streaming Pipeline",
        "## Interactive Dashboard",
        "## Validation",
        "## 项目背景",
        "## 仓库结构",
        "## 本地配置",
        "## 批处理管道",
        "## 流式管道",
        "## 交互式仪表板",
        "## 验证方法",
    ):
        assert obsolete not in observed_h2


def test_public_readme_explains_platform_design_and_evidence_in_both_languages() -> None:
    project_root = Path(__file__).resolve().parents[1]
    readme = (project_root / "README.md").read_text(encoding="utf-8")
    english_anchor = readme.index('<a id="english"></a>')
    chinese_anchor = readme.index('<a id="中文"></a>')
    english = readme[english_anchor:chinese_anchor]
    chinese = readme[chinese_anchor:]

    assert_exact_h3_headings(
        h2_section(english, "Project Scope and Data"),
        ("### Platform Objective", "### Data Sources and Their Roles"),
    )
    assert_exact_h3_headings(
        h2_section(english, "Platform Design and Implementation"),
        (
            "### End-to-End Architecture",
            "### Batch Ingestion and Data Quality",
            "### Spatial Warehouse",
            "### Streaming and MQTT Controls",
            "### Interactive Dashboard",
        ),
    )
    assert_exact_h3_headings(
        h2_section(english, "Outcomes and Interpretation"),
        (
            "### Batch and Spatial Outputs",
            "### Streaming and Dashboard Evidence",
            "### Validation Evidence",
        ),
    )
    assert_exact_h3_headings(
        h2_section(chinese, "项目范围与数据"),
        ("### 平台目标", "### 数据来源及其作用"),
    )
    assert_exact_h3_headings(
        h2_section(chinese, "平台设计与实现"),
        (
            "### 端到端架构",
            "### 批处理接入与数据质量",
            "### 空间数据仓库",
            "### 流式消息与 MQTT 控制",
            "### 交互地图",
        ),
    )
    assert_exact_h3_headings(
        h2_section(chinese, "成果与解释"),
        ("### 批处理与空间结果", "### 流处理与交互地图证据", "### 验证证据"),
    )

    assert english[: english.index("## Project Scope and Data")].count("![") == 1
    assert chinese[: chinese.index("## 项目范围与数据")].count("![") == 1
    for image in (
        "docs/images/interactive_energy_dashboard.png",
        "docs/images/abs_business_by_state_2024.png",
        "docs/images/nger_power_station_baseline.png",
    ):
        assert readme.count(image) == 2


def test_public_readme_distinguishes_source_roles_and_dated_results() -> None:
    project_root = Path(__file__).resolve().parents[1]
    readme = (project_root / "README.md").read_text(encoding="utf-8")
    english_anchor = readme.index('<a id="english"></a>')
    chinese_anchor = readme.index('<a id="中文"></a>')
    english = readme[english_anchor:chinese_anchor]
    chinese = readme[chinese_anchor:]

    for source in ("ABS Data by Region", "NGER publications", "power-station and geospatial inputs", "OpenElectricity API v4"):
        assert source in english
    for source in ("ABS Data by Region", "NGER 发布数据", "电站与地理空间输入", "OpenElectricity API v4"):
        assert source in chinese

    for phrase in (
        "Publicly reacquirable",
        "Local snapshot required for strict baseline",
        "Changes by release",
        "Changes with the operating roster and request window",
        "4,913 × 155",
        "4,913 / 4,913",
        "15 matched checkpoints",
        "three explained source differences",
        "Generated 2026-08-10",
        "exactly three MQTT messages",
        "three active facility markers",
    ):
        assert phrase in english
    for phrase in (
        "可从官方公开来源重新获取",
        "严格基线需要本地快照",
        "会随发布版本变化",
        "会随在运设施名单和请求时间窗变化",
        "4,913 × 155",
        "4,913 / 4,913",
        "15 个一致检查点",
        "3 个已解释的数据源差异",
        "生成于 2026-08-10",
        "固定三条 MQTT 消息",
        "三个活动设施标记",
    ):
        assert phrase in chinese


def test_public_candidate_omits_personal_identifiers_and_secrets() -> None:
    project_root = Path(__file__).resolve().parents[1]
    completed = subprocess.run(
        ["git", "ls-files"],
        cwd=project_root,
        capture_output=True,
        check=True,
        text=True,
    )
    text_paths = [
        project_root / line
        for line in completed.stdout.splitlines()
        if line and Path(line).suffix.lower() not in PUBLIC_BINARY_SUFFIXES
    ]
    identity_offenders = []
    academic_offenders = []
    email_offenders = []
    secret_offenders = []
    home_path_offenders = []

    for path in text_paths:
        text = path.read_text(encoding="utf-8")
        relative = path.relative_to(project_root).as_posix()
        if normalized_phrase_digests(f"{relative} {text}") & FORBIDDEN_ACADEMIC_DIGESTS:
            academic_offenders.append(relative)
        if EMAIL_ADDRESS.search(text):
            email_offenders.append(relative)
        if PERSONAL_HOME_PATH.search(text):
            home_path_offenders.append(relative)

        for line in text.splitlines():
            assignment = CONFIG_ASSIGNMENT.fullmatch(line)
            if not assignment or not SECRET_FIELD.search(assignment.group(1)):
                continue
            value = assignment.group(2).strip().strip("'\"")
            if value and not SAFE_SECRET_PLACEHOLDER.fullmatch(value):
                secret_offenders.append(relative)

        tokens = NAME_TOKEN.findall(f"{relative} {text}")
        for first, second in zip(tokens, tokens[1:]):
            normalized = f"{first} {second}".lower().encode("utf-8")
            digest = hashlib.sha256(normalized).hexdigest()
            if digest in FORBIDDEN_IDENTITY_DIGESTS:
                identity_offenders.append(relative)
                break

    assert sorted(set(identity_offenders)) == []
    assert sorted(set(academic_offenders)) == []
    assert sorted(set(email_offenders)) == []
    assert sorted(set(secret_offenders)) == []
    assert sorted(set(home_path_offenders)) == []
