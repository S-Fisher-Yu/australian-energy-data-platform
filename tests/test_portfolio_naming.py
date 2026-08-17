from __future__ import annotations

import hashlib
import json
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
FORBIDDEN_CHINESE_PORTFOLIO_FRAMING_DIGESTS = {
    "867bee5a21c3cc89406c3812fc4e7028bd3072a01ce5760855e00daaf5d5db07",
    "d8a90116ab01b6455baadd303cff716633fc3c567e25cbba983cf4a3b0ac7440",
    "c836cd21e4fcf10d2042d74e1a5e3162aaf3b05b64ea41955bd5e1ecfac59652",
    "416a142e71da6cdf8343149466d5ff61dcc1ea8d4aa61c9f0a731bccd5e94689",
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


def character_ngram_digests(text: str, widths: tuple[int, ...]) -> set[str]:
    normalized = "".join(character.lower() for character in text if character.isalnum())
    return {
        hashlib.sha256(normalized[index : index + width].encode("utf-8")).hexdigest()
        for width in widths
        for index in range(0, len(normalized) - width + 1)
    }


def assert_exact_h2_headings(text: str, headings: tuple[str, ...]) -> None:
    observed = tuple(re.findall(r"^## [^#].*$", text, flags=re.MULTILINE))
    assert observed == headings


def h2_section(text: str, heading: str) -> str:
    start = text.index(f"## {heading}")
    following = text.find("\n## ", start + 1)
    return text[start:] if following == -1 else text[start:following]


def h3_section(text: str, heading: str) -> str:
    start = text.index(f"### {heading}")
    following = text.find("\n### ", start + 1)
    return text[start:] if following == -1 else text[start:following]


def numbered_path_section(text: str, label: str) -> str:
    match = re.search(rf"^### {re.escape(label)}[^\n]*$", text, flags=re.MULTILINE)
    assert match is not None
    following = text.find("\n### ", match.end())
    return text[match.start() :] if following == -1 else text[match.start() : following]


def assert_each_powershell_block_has_explanation(
    section: str, labels: tuple[str, ...]
) -> None:
    blocks = tuple(
        re.finditer(r"```powershell\s*\n.*?\n```", section, flags=re.DOTALL)
    )
    assert blocks
    for index, block in enumerate(blocks):
        boundaries = [len(section)]
        if index + 1 < len(blocks):
            boundaries.append(blocks[index + 1].start())
        next_h3 = re.search(r"^### [^#].*$", section[block.end() :], flags=re.MULTILINE)
        if next_h3 is not None:
            boundaries.append(block.end() + next_h3.start())
        explanation = section[block.end() : min(boundaries)]
        missing = [label for label in labels if label not in explanation]
        assert missing == [], (
            f"PowerShell block lacks explanation fields {missing}:\n{block.group(0)}"
        )


def assert_exact_h3_headings(text: str, headings: tuple[str, ...]) -> None:
    observed = tuple(re.findall(r"^### [^#].*$", text, flags=re.MULTILINE))
    assert observed == headings


def markdown_data_rows(text: str) -> tuple[tuple[str, ...], ...]:
    rows = []
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = tuple(cell.strip() for cell in line.strip("|").split("|"))
        if cells[0] == "Source" or cells[0] == "数据源":
            continue
        if all(set(cell) <= {"-", ":"} for cell in cells):
            continue
        rows.append(cells)
    return tuple(rows)


def test_heading_contract_rejects_duplicate_and_extra_h2_headings() -> None:
    approved = ("## One", "## Two")

    with pytest.raises(AssertionError):
        assert_exact_h2_headings("## One\n## One\n## Two\n", approved)
    with pytest.raises(AssertionError):
        assert_exact_h2_headings("## One\n## Extra\n## Two\n", approved)


def test_powershell_explanation_contract_checks_every_block_independently() -> None:
    labels = ("Purpose:", "Runs:", "Cost:", "Output:", "Success:", "Supports:")
    broken = """### Example
```powershell
first-command
```

**Purpose:** first. **Runs:** first. **Cost:** none. **Output:** first.
**Success:** zero. **Supports:** first.

```powershell
second-command
```

**Purpose:** second. **Runs:** second. **Cost:** none. **Output:** second.
**Success:** zero.
"""

    with pytest.raises(AssertionError, match="Supports"):
        assert_each_powershell_block_has_explanation(broken, labels)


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


def test_notebook_builders_assign_content_stable_cell_ids() -> None:
    project_root = Path(__file__).resolve().parents[1]
    for relative in (
        "scripts/build_emissions_power_stations_notebook.py",
        "scripts/build_spatial_warehouse_notebook.py",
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
    english_scope = h2_section(english, "Project Scope and Data")
    english_design = h2_section(english, "Platform Design and Implementation")
    english_outcomes = h2_section(english, "Outcomes and Interpretation")
    chinese_scope = h2_section(chinese, "项目范围与数据")
    chinese_design = h2_section(chinese, "平台设计与实现")
    chinese_outcomes = h2_section(chinese, "成果与解释")
    chinese_key_results = h2_section(chinese, "核心成果")

    assert markdown_data_rows(english_scope) == (
        (
            "[ABS Data by Region 2011–24](https://www.abs.gov.au/methodologies/data-region-methodology/2011-24)",
            "Business, employment, building, and regional context; cleaned in batch Notebook 01.",
            "Publicly reacquirable from the official workbook.",
            "Changes by release and possible source revision.",
        ),
        (
            "[CER NGER publications](https://cer.gov.au/markets/reports-and-data)",
            "Facility production, energy use, and Scope 1/2 emissions; cleaned in batch Notebook 02.",
            "Official pre-coordinate files are public. Local snapshot required for strict baseline because `NGER_FINAL.csv` includes retained coordinate augmentation.",
            "Annual reporting releases and later corrections can change.",
        ),
        (
            "[CER power-station and geospatial inputs](https://cer.gov.au/markets/reports-and-data/large-scale-renewable-energy-data/historical-large-scale-renewable-energy-supply-data)",
            "Station name, state, capacity, fuel, and coordinates; prepared in batch Notebook 02.",
            "The official station list is public. Local snapshot required for strict baseline because `PS_FINAL.csv` and the original coordinate cache are not public.",
            "Station registers and fresh geocoding results can change.",
        ),
        (
            "[OpenElectricity API v4](https://docs.openelectricity.org.au/api-reference/overview/)",
            "Five-minute facility power and emissions plus regional price and demand; materialized in streaming Notebook 04.",
            "Reacquirable through provider access with a locally configured API key; responses are not committed.",
            "The visible operating roster can change; the workflow request window remains fixed at `[2026-05-01, 2026-05-08)`.",
        ),
        (
            "[OpenStreetMap](https://www.openstreetmap.org/copyright)",
            "Base-map tiles used by the Notebook 05 facility map.",
            "Publicly reacquirable under the provider's usage and attribution terms.",
            "Tile styling and availability can change independently of analytical data.",
        ),
    )
    assert markdown_data_rows(chinese_scope) == (
        (
            "[ABS Data by Region 2011–24](https://www.abs.gov.au/methodologies/data-region-methodology/2011-24)",
            "为企业、就业、建筑和区域背景提供数据；由批处理 Notebook 01 清洗。",
            "可从官方公开来源重新获取工作簿。",
            "会随发布版本变化，也可能发生来源修订。",
        ),
        (
            "[CER NGER 发布数据](https://cer.gov.au/markets/reports-and-data)",
            "提供设施生产、能源使用以及 Scope 1/2 排放；由批处理 Notebook 02 清洗。",
            "官方未附加坐标的文件可公开获取；由于 `NGER_FINAL.csv` 包含保留的坐标增强结果，严格基线需要本地快照。",
            "年度报告和后续修订可能改变内容。",
        ),
        (
            "[CER 电站与地理空间输入](https://cer.gov.au/markets/reports-and-data/large-scale-renewable-energy-data/historical-large-scale-renewable-energy-supply-data)",
            "提供电站名称、州、容量、燃料和坐标；由批处理 Notebook 02 准备。",
            "官方电站清单可公开获取；由于 `PS_FINAL.csv` 和原坐标缓存不公开，严格基线需要本地快照。",
            "电站清单和重新地理编码的结果都可能变化。",
        ),
        (
            "[OpenElectricity API v4](https://docs.openelectricity.org.au/api-reference/overview/)",
            "提供五分钟频率的设施功率、排放及区域价格与需求；由流处理 Notebook 04 物化。",
            "配置本地 API Key 后可通过供应方访问；API 响应不提交到仓库。",
            "可见的在运设施名单会变化；流程请求窗口固定为 `[2026-05-01, 2026-05-08)`。",
        ),
        (
            "[OpenStreetMap](https://www.openstreetmap.org/copyright)",
            "为 Notebook 05 的设施地图提供底图瓦片。",
            "遵守供应方使用和署名条款时可公开重新获取。",
            "底图样式和可用性可能独立于分析数据发生变化。",
        ),
    )

    for phrase in (
        "4,913 × 155",
        "4,913 / 4,913",
        "exactly three MQTT messages",
        "three active facility markers",
    ):
        assert phrase in english_outcomes
    for phrase in (
        "4,913 × 155",
        "4,913 / 4,913",
        "固定三条 MQTT 消息",
        "三个活动设施标记",
    ):
        assert phrase in chinese_outcomes

    assert "source workbook headers and column names" in english_design
    assert "legacy headers and columns" not in english_design
    assert "规范源工作簿的表头和字段名称" in chinese_design
    assert "4,913 行记录均具有非空几何对象" in chinese_key_results


def test_readme_validation_evidence_matches_the_committed_summary() -> None:
    project_root = Path(__file__).resolve().parents[1]
    readme = (project_root / "README.md").read_text(encoding="utf-8")
    summary = json.loads(
        (project_root / "docs" / "validation_summary.json").read_text(
            encoding="utf-8"
        )
    )
    generated_date = summary["generated_at"].split("T", 1)[0]
    checkpoint_counts = {
        status: sum(item["status"] == status for item in summary["checkpoints"])
        for status in (
            "MATCH",
            "EXPLAINED DIFFERENCE",
            "BLOCKED BY MISSING ACCESS",
        )
    }
    explained_checkpoints = [
        item
        for item in summary["checkpoints"]
        if item["status"] == "EXPLAINED DIFFERENCE"
    ]
    assert explained_checkpoints
    assert all(
        "operating roster" in item["note"]
        and "facility statuses changed" in item["note"]
        for item in explained_checkpoints
    )
    completed_notebooks = sum(
        notebook["status"] == "COMPLETED" and notebook["error_outputs"] == 0
        for notebook in summary["notebooks"]
    )
    post_rebuild = next(
        stage
        for stage in summary["stages"]
        if stage["name"] == "post_rebuild_full_suite"
    )
    passed_match = re.fullmatch(r"(\d+) passed in [0-9.]+s", post_rebuild["detail"])
    assert passed_match is not None
    passed_tests = int(passed_match.group(1))
    assert all(stage["status"] != "FAILED" for stage in summary["stages"])
    assert completed_notebooks == len(summary["notebooks"])

    english_anchor = readme.index('<a id="english"></a>')
    chinese_anchor = readme.index('<a id="中文"></a>')
    english = readme[english_anchor:chinese_anchor]
    chinese = readme[chinese_anchor:]
    english_key_results = h2_section(english, "Key Results")
    english_outcomes = h2_section(english, "Outcomes and Interpretation")
    chinese_key_results = h2_section(chinese, "核心成果")
    chinese_outcomes = h2_section(chinese, "成果与解释")

    english_facts = (
        f"generated {generated_date}",
        f"{checkpoint_counts['MATCH']} matched checkpoints",
        f"{checkpoint_counts['EXPLAINED DIFFERENCE']} explained source differences",
        f"{checkpoint_counts['BLOCKED BY MISSING ACCESS']} blocked checks",
        f"{completed_notebooks} completed Notebooks",
        f"{passed_tests} passed post-rebuild tests",
    )
    chinese_facts = (
        f"生成于 {generated_date}",
        f"{checkpoint_counts['MATCH']} 个一致检查点",
        f"{checkpoint_counts['EXPLAINED DIFFERENCE']} 个已解释的数据源差异",
        f"{checkpoint_counts['BLOCKED BY MISSING ACCESS']} 个阻塞检查",
        f"{completed_notebooks} 个完成的 Notebook",
        f"重建后通过的 {passed_tests} 项测试",
    )
    for fact in english_facts:
        assert fact in english_key_results
        assert fact in english_outcomes
    for fact in chinese_facts:
        assert fact in chinese_key_results
        assert fact in chinese_outcomes

    assert "latest successful repository validation snapshot" in english_outcomes
    assert "unobserved current run" not in english_outcomes
    assert "older snapshot" not in english_outcomes
    assert "future reruns may differ again" in english_outcomes
    assert "3 explained differences come from the documented" in english_outcomes
    assert "operating-roster drift" in english_outcomes

    assert "当前仓库最新一次成功验证的证据快照" in chinese_outcomes
    assert "未经执行的当前结果" not in chinese_outcomes
    assert "较早快照" not in chinese_outcomes
    assert "未来重跑结果仍可能不同" in chinese_outcomes
    assert "3 个已解释差异均来自已记录的" in chinese_outcomes
    assert "在运设施名单漂移" in chinese_outcomes


def test_chinese_readme_uses_repository_evidence_framing() -> None:
    project_root = Path(__file__).resolve().parents[1]
    readme = (project_root / "README.md").read_text(encoding="utf-8")
    chinese = readme[readme.index('<a id="中文"></a>') :]

    observed = character_ngram_digests(chinese, (4, 5, 6, 8))

    assert observed.isdisjoint(FORBIDDEN_CHINESE_PORTFOLIO_FRAMING_DIGESTS)
    assert "查看仓库证据" in chinese
    assert "既有证据快照" in chinese
    assert "已记录的地图证据" in chinese


def test_readme_scopes_commands_and_explanations_to_each_bilingual_path() -> None:
    project_root = Path(__file__).resolve().parents[1]
    readme = (project_root / "README.md").read_text(encoding="utf-8")
    english_anchor = readme.index('<a id="english"></a>')
    chinese_anchor = readme.index('<a id="中文"></a>')
    english_use = h2_section(
        readme[english_anchor:chinese_anchor], "Use, Reproduce, and Verify"
    )
    chinese_use = h2_section(readme[chinese_anchor:], "使用、复现与验证")
    english_setup = h3_section(english_use, "From Zero on Windows")
    chinese_setup = h3_section(chinese_use, "Windows 从零准备")
    for value in (
        "git clone https://github.com/S-Fisher-Yu/australian-energy-data-platform.git",
        "Set-Location australian-energy-data-platform",
        r"python -m venv .venv",
        r'.\.venv\Scripts\python.exe -m pip install -e ".[dev]"',
        r"Copy-Item .env.example .env",
    ):
        assert value in english_setup
        assert value in chinese_setup
    english_paths = {
        2: numbered_path_section(english_use, "Path 2"),
        3: numbered_path_section(english_use, "Path 3"),
        4: numbered_path_section(english_use, "Path 4"),
    }
    chinese_paths = {
        2: numbered_path_section(chinese_use, "路径 2"),
        3: numbered_path_section(chinese_use, "路径 3"),
        4: numbered_path_section(chinese_use, "路径 4"),
    }
    assert english_paths[3].startswith(
        "### Path 3 — Public-Source and Bounded Streaming Workflow"
    )
    assert chinese_paths[3].startswith("### 路径 3：公开源与有限流处理流程")

    commands = {
        2: (
            r".\.venv\Scripts\python.exe -m pytest tests\test_portfolio_naming.py tests\test_validation.py -q",
        ),
        3: (
            "01_abs_business_data.ipynb",
            "04_openelectricity_stream.ipynb",
            "ENERGY_PLATFORM_RUN_HISTORICAL_RETRIEVAL",
            "ENERGY_PLATFORM_RUN_MQTT_SMOKE",
            "ENERGY_PLATFORM_RUN_CONTINUOUS_REPLAY",
        ),
        4: (
            r".\.venv\Scripts\python.exe scripts\create_project_database.py",
            "NGER_FINAL.csv",
            "PS_FINAL.csv",
            "02_emissions_and_power_stations.ipynb",
            "03_spatial_energy_warehouse.ipynb",
            "ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT",
            "05_interactive_energy_dashboard.ipynb",
            "ENERGY_PLATFORM_RUN_DASHBOARD_SUBSCRIBER",
            r".\.venv\Scripts\python.exe -m pytest -q",
            r".\.venv\Scripts\python.exe scripts\run_validation.py",
        ),
    }
    english_labels = (
        "Purpose:",
        "Runs:",
        "Cost or side effect:",
        "Output:",
        "Success check:",
        "Supports:",
    )
    chinese_labels = (
        "用途：",
        "实际执行：",
        "成本或副作用：",
        "输出：",
        "成功检查：",
        "支持的结论：",
    )
    for path_number, required in commands.items():
        for value in required:
            assert value in english_paths[path_number]
            assert value in chinese_paths[path_number]

    for section in (english_setup, *english_paths.values()):
        assert_each_powershell_block_has_explanation(section, english_labels)
    for section in (chinese_setup, *chinese_paths.values()):
        assert_each_powershell_block_has_explanation(section, chinese_labels)

    for forbidden in (
        "05_interactive_energy_dashboard.ipynb",
        "ENERGY_PLATFORM_RUN_DASHBOARD_SUBSCRIBER",
        "facility_metadata_mv",
    ):
        assert forbidden not in english_paths[3]
        assert forbidden not in chinese_paths[3]

    for path2 in (english_paths[2], chinese_paths[2]):
        assert r".\.venv\Scripts\python.exe -m pytest -q" not in path2
        assert r".\.venv\Scripts\python.exe scripts\run_validation.py" not in path2


def test_path_one_navigation_matches_the_actual_figure_locations() -> None:
    project_root = Path(__file__).resolve().parents[1]
    readme = (project_root / "README.md").read_text(encoding="utf-8")
    english_anchor = readme.index('<a id="english"></a>')
    chinese_anchor = readme.index('<a id="中文"></a>')
    english_use = h2_section(
        readme[english_anchor:chinese_anchor], "Use, Reproduce, and Verify"
    )
    chinese_use = h2_section(readme[chinese_anchor:], "使用、复现与验证")
    english_path1 = numbered_path_section(english_use, "Path 1")
    chinese_path1 = numbered_path_section(chinese_use, "路径 1")

    assert (
        "the dashboard image at the top of this README and the two figures and "
        "conclusions in [Outcomes and Interpretation]"
    ) in english_path1
    assert (
        "README 顶部的交互地图，再阅读[成果与解释](#成果与解释)中的两张图和结论"
    ) in chinese_path1


def test_readme_relative_file_links_exist() -> None:
    project_root = Path(__file__).resolve().parents[1]
    readme = (project_root / "README.md").read_text(encoding="utf-8")
    targets = re.findall(r"\[[^]]+\]\((?!https?://|#)([^)#]+)(?:#[^)]+)?\)", readme)
    missing = sorted({target for target in targets if not (project_root / target).exists()})
    assert missing == []


def test_readme_documents_the_fixed_window_and_dashboard_prerequisite() -> None:
    project_root = Path(__file__).resolve().parents[1]
    readme = (project_root / "README.md").read_text(encoding="utf-8")
    english_anchor = readme.index('<a id="english"></a>')
    chinese_anchor = readme.index('<a id="中文"></a>')
    english_use = h2_section(
        readme[english_anchor:chinese_anchor], "Use, Reproduce, and Verify"
    )
    chinese_use = h2_section(readme[chinese_anchor:], "使用、复现与验证")
    english_path3 = numbered_path_section(english_use, "Path 3")
    english_path4 = numbered_path_section(english_use, "Path 4")
    chinese_path3 = numbered_path_section(chinese_use, "路径 3")
    chinese_path4 = numbered_path_section(chinese_use, "路径 4")

    assert "public clone cannot reproduce the unpublished historical snapshots" in english_use
    assert "仅下载公开仓库无法复现未公开的历史快照" in chinese_use
    assert "Path 2 does not require PostgreSQL" in numbered_path_section(
        english_use, "Path 2"
    )
    assert "路径 2 不需要 PostgreSQL" in numbered_path_section(chinese_use, "路径 2")
    assert "provider's currently visible `operating` roster" in english_path3
    assert "fixed historical window `[2026-05-01, 2026-05-08)`" in english_path3
    assert "供应方当前可见的 `operating` 名单" in chinese_path3
    assert "固定历史时间窗 `[2026-05-01, 2026-05-08)`" in chinese_path3
    assert "Path 3 stops after the bounded Notebook 04 publisher smoke" in english_path3
    assert "路径 3 到有限 Notebook 04 发布端冒烟即结束" in chinese_path3

    english_prerequisite = (
        "complete Notebook 03 in Path 4, or already have a locally verified "
        "874-row `facility_metadata_mv`"
    )
    chinese_prerequisite = (
        "完成路径 4 的 Notebook 03，或本地已经有经过验证的 874 行 "
        "`facility_metadata_mv`"
    )
    assert english_prerequisite in english_path4
    assert chinese_prerequisite in chinese_path4
    assert english_path4.index(english_prerequisite) < english_path4.index(
        "05_interactive_energy_dashboard.ipynb"
    )
    assert chinese_path4.index(chinese_prerequisite) < chinese_path4.index(
        "05_interactive_energy_dashboard.ipynb"
    )
    for phrase in (
        "The full suite connects to local PostgreSQL",
        "requires the verified 874-row `facility_metadata_mv`",
        "does not enable network smoke, execute Notebooks, or replace tables",
        "a successful run rewrites `docs/validation_report.md` and "
        "`docs/validation_summary.json`",
        "only a failed run that reaches summary rendering writes diagnostics under "
        "ignored `logs/validation_failed/` while preserving those public files",
        "Configuration loading, lock acquisition, or an unrecoverable startup error "
        "can exit earlier; use the terminal error as the diagnostic source",
    ):
        assert phrase in english_path4
    for phrase in (
        "完整测试套件会连接本地 PostgreSQL",
        "需要经过验证的 874 行 `facility_metadata_mv`",
        "不会启动网络冒烟、执行 Notebook 或替换数据表",
        "成功运行才会重写 `docs/validation_report.md` 和 "
        "`docs/validation_summary.json`",
        "只有进入汇总渲染阶段的失败运行才会把诊断写入已忽略的 "
        "`logs/validation_failed/`，同时保留这些公开文件",
        "配置加载、运行锁获取或不可恢复的启动错误可能在此之前退出；"
        "此时以终端错误作为诊断来源",
    ):
        assert phrase in chinese_path4


def test_dashboard_walkthrough_uses_one_guid_topic_and_cleans_both_windows() -> None:
    project_root = Path(__file__).resolve().parents[1]
    readme = (project_root / "README.md").read_text(encoding="utf-8")
    english_anchor = readme.index('<a id="english"></a>')
    chinese_anchor = readme.index('<a id="中文"></a>')
    english_path4 = numbered_path_section(
        h2_section(readme[english_anchor:chinese_anchor], "Use, Reproduce, and Verify"),
        "Path 4",
    )
    chinese_path4 = numbered_path_section(
        h2_section(readme[chinese_anchor:], "使用、复现与验证"), "路径 4"
    )

    for section in (english_path4, chinese_path4):
        normalized = section.lower()
        assert "[guid]::NewGuid()" in section
        assert '"australian-energy/facility/smoke/$' in section
        assert "Read-Host" in section
        assert "$env:ENERGY_PLATFORM_MQTT_SMOKE_TOPIC = $sharedMqttTopic" in section
        assert '$env:MQTT_TOPIC = "australian-energy/facility"' in section
        assert "manual-dashboard" not in section
        assert section.count("try {") >= 3
        assert normalized.count("env:energy_platform_run_dashboard_subscriber") >= 2
        assert normalized.count("env:energy_platform_run_mqtt_smoke") >= 2
        assert normalized.count("env:energy_platform_mqtt_smoke_topic") >= 2
        assert normalized.count("env:mqtt_topic") >= 4

    assert "copy the printed topic into window 2" in english_path4
    assert "把窗口 1 打印的 topic 复制到窗口 2" in chinese_path4


def test_reconstruction_log_links_dated_validation_instead_of_freezing_suite_size() -> None:
    project_root = Path(__file__).resolve().parents[1]
    log = (project_root / "docs" / "reconstruction_log.md").read_text(
        encoding="utf-8"
    )

    assert "[dated validation report](validation_report.md)" in log
    assert re.search(r"\b\d+[ -]test suite\b", log, flags=re.IGNORECASE) is None


def test_readme_maps_repository_areas_and_evidence_to_reproduction_stages() -> None:
    project_root = Path(__file__).resolve().parents[1]
    readme = (project_root / "README.md").read_text(encoding="utf-8")
    english_anchor = readme.index('<a id="english"></a>')
    chinese_anchor = readme.index('<a id="中文"></a>')
    english = readme[english_anchor:chinese_anchor]
    chinese = readme[chinese_anchor:]
    english_map = h3_section(
        h2_section(english, "Use, Reproduce, and Verify"), "Repository Map"
    )
    chinese_map = h3_section(h2_section(chinese, "使用、复现与验证"), "仓库导览")
    english_docs = h2_section(english, "Further Documentation")
    chinese_docs = h2_section(chinese, "扩展文档")

    for target in (
        "src/australian_energy/",
        "notebooks/batch/",
        "notebooks/streaming/",
        "sql/",
        "scripts/",
        "tests/",
        "docs/",
        "data/",
    ):
        assert f"]({target})" in english_map
        assert f"]({target})" in chinese_map

    for target in (
        "docs/architecture.md",
        "docs/data_dictionary.md",
        "docs/validation_report.md",
        "docs/reconstruction_log.md",
        "data/README.md",
    ):
        assert f"]({target})" in english_docs
        assert f"]({target})" in chinese_docs

    assert "Path 2 does not invoke these scripts" in english_map
    assert "database setup and complete validation run in Path 4" in english_map
    assert "路径 2 不调用这些脚本" in chinese_map
    assert "路径 4 执行数据库准备与完整验证" in chinese_map

    assert "private_guides" not in readme
    assert "interview" not in readme.lower()
    assert "contribution" not in readme.lower()


def test_public_narrative_omits_non_project_provenance() -> None:
    project_root = Path(__file__).resolve().parents[1]
    narrative_files = (
        project_root / "README.md",
        project_root / "data" / "README.md",
        *(project_root / "docs").glob("*.md"),
    )
    # Keep policy vocabulary encoded so the tracked-file scanner does not
    # report its own contract source as a public narrative finding.
    forbidden_hex = (
        "61737369676e6d656e74",
        "636f75727365776f726b",
        "434f4d5035333339",
        "556e6976657273697479206f66205379646e6579",
        "7465616d206d656d626572",
        "7465616d206d656d62657273",
        "636f6e747269627574696f6e",
        "636f6e747269627574696f6e73",
        "7072697661746520636f757273652065766964656e6365",
        "707269766174652065766964656e6365",
        "7072697661746520686973746f726963616c2065766964656e6365",
        "636f6e7472696275746f72206964656e746974696573",
        "636f6e7472696275746f72206964656e74696669657273",
    )
    forbidden_terms = tuple(
        bytes.fromhex(value).decode("ascii") for value in forbidden_hex
    )
    forbidden = re.compile(
        "|".join(rf"\b{re.escape(term)}\b" for term in forbidden_terms),
        flags=re.IGNORECASE,
    )
    offenders = {
        path.relative_to(project_root).as_posix(): sorted(
            {
                match.group(0)
                for match in forbidden.finditer(path.read_text(encoding="utf-8"))
            }
        )
        for path in narrative_files
        if forbidden.search(path.read_text(encoding="utf-8"))
    }

    git_safe_directory = project_root.resolve().as_posix()
    tracked_notebooks = subprocess.run(
        [
            "git",
            "-c",
            f"safe.directory={git_safe_directory}",
            "ls-files",
            "--",
            "notebooks/**/*.ipynb",
        ],
        cwd=project_root,
        capture_output=True,
        check=True,
        text=True,
    )
    for relative in tracked_notebooks.stdout.splitlines():
        path = project_root / relative
        notebook = json.loads(path.read_text(encoding="utf-8"))
        markdown = "\n".join(
            "".join(cell.get("source", []))
            for cell in notebook["cells"]
            if cell.get("cell_type") == "markdown"
        )
        matches = sorted({match.group(0) for match in forbidden.finditer(markdown)})
        if matches:
            offenders[path.relative_to(project_root).as_posix()] = matches

    assert offenders == {}


def test_tracked_repository_omits_personal_identifiers_and_secrets() -> None:
    project_root = Path(__file__).resolve().parents[1]
    git_safe_directory = project_root.resolve().as_posix()
    completed = subprocess.run(
        ["git", "-c", f"safe.directory={git_safe_directory}", "ls-files"],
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
    framing_offenders = []
    framing_digests = {
        "e06f8cfc39f12aa98dffbc04587ed1a5cf4d65889ec9b02d4cf4b9b94df22e69",
        "293f1d2ee206a7cbebe633764a26ea455bd39f494a774a7289f8663da31916a2",
        "3d83d3bdc1622ec8414b2540aa85f0b1664c360a01358e5519cad26261c25a44",
        "39bbae91b1528922ac3646f1954545f3055f11fc9a2eccbe27178d18215937c1",
        "daee6cb2bdb87043d6cbcc287277a65d94936b3f93b9bda3f0ead0cd03bd366c",
        "3bf69670827efbe48bf4cb8a2cd0547e8a7c3119381bd331188c0c591ed1fca0",
        "d142b1d54e3203a3048847c5451552c2aea2a1ede8ac7bc433b2343b69579727",
        "237c477ed7d50dacc51c35c4e72cb783d5e4e2dc864ee8245464d5069a8b4fa1",
        "eac6576c2259b5d88ef2322e35a8eb378a76bd1a45eda776364d841afb26b4b4",
        "fb431d20cca6d3f2fd23927aecc76ab2765801566d1af36263066a95a00c4b66",
        "342376680205dbde461488c7a24dd5ef99e01d79375088382509e651e6736d53",
        "d0bee3b0e3357e828e5d7faac1109451975cca7efec836202e85a4294bf6599c",
        "d799cfe0aed7db9a37217ef470622a5f9a325bc9927e1825affa2eaa5f5d9ff3",
        "0995cd1c7fe422a763fcd29cca20617db54ed0dc59d4e6f252938260f11ff32f",
        "51a47357ef576f6f762b3e9ef96c4624f4902316fab657fa4071e15ef549d054",
        "6e65d784176177e4e9865bd21522461faa1db5bced2035aad1382741880fab4d",
        "85cfb0e27a271fc98af044539f8f296ab0103011bd602974585a0887d6e89553",
        "7ed79379a6f825138b3b4fe875152c852181e99805e36390fbbd8b33f3499418",
        "a06e0563c3bf2ed2e8d2de6ba17343016231dd26a65f8e9a865f91b3c8023d55",
        "c9569ad6cb5594fab45143d16dd200a16f8cae3dbfe1e5b8544171737ddd0acd",
    }

    for path in text_paths:
        text = path.read_text(encoding="utf-8")
        relative = path.relative_to(project_root).as_posix()
        if normalized_phrase_digests(f"{relative} {text}") & FORBIDDEN_ACADEMIC_DIGESTS:
            academic_offenders.append(relative)
        if EMAIL_ADDRESS.search(text):
            email_offenders.append(relative)
        if PERSONAL_HOME_PATH.search(text):
            home_path_offenders.append(relative)
        if normalized_phrase_digests(f"{relative} {text}") & framing_digests:
            framing_offenders.append(relative)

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
    assert sorted(set(framing_offenders)) == []
