"""Round-trip FOMOD metadata using installation behaviour as the option identity."""

from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

import pytest

from transbridge.application.fomod.review import ReviewOptions, ReviewSession
from transbridge.fomod.pipeline import FomodPipeline
from transbridge.fomod.xml_candidates import prepare_xml
from transbridge.fomod.xml_fidelity import parse_fomod_xml


def _installer(options, *, flag=False):
    plugins = ""
    for key, name, description in options:
        files = (
            f'<conditionFlags><flag name="variant">{key}</flag></conditionFlags>'
            if flag
            else f'<files><file source="{key}.esp"/></files>'
        )
        plugins += f'<plugin name="{name}"><description>{description}</description>{files}</plugin>'
    return (
        '<config><installSteps><installStep name="Choose"><optionalFileGroups><group name="Colors">'
        f'<plugins order="Explicit">{plugins}</plugins>'
        "</group></optionalFileGroups></installStep></installSteps></config>"
    )


def _roots(tmp_path, new, old, baseline=None):
    roots = []
    for name, content in (("new", new), ("old", old), ("baseline", baseline)):
        if content is None:
            roots.append(None)
            continue
        root = tmp_path / name
        (root / "fomod").mkdir(parents=True)
        (root / "fomod/ModuleConfig.xml").write_text(content, encoding="utf-8")
        roots.append(root)
    return roots


def _run(roots, options=ReviewOptions()):
    session = ReviewSession(options)
    prepare_xml(*roots, review=session, llm=None, target_locale="zh_CN", cancellation=None)
    return session.report()


def _choices(path: Path):
    return [(e.get("name"), e.findtext("description")) for e in ET.parse(path).iter("plugin")]


RED = ("Red", "Red", "Select red")
BLUE = ("Blue", "Blue", "Select blue")
GREEN = ("Green", "Green", "Select green")
CN_RED = ("Red", "红色", "选择红色")
CN_BLUE = ("Blue", "蓝色", "选择蓝色")


@pytest.mark.parametrize("flag", [True, False])
@pytest.mark.parametrize("new", [[GREEN, BLUE, RED], [BLUE], [BLUE, RED]])
def test_historical_options_match_across_insert_remove_and_reorder(tmp_path, new, flag):
    roots = _roots(
        tmp_path,
        _installer(new, flag=flag),
        _installer([CN_RED, CN_BLUE], flag=flag),
        _installer([RED, BLUE], flag=flag),
    )
    report = _run(roots)
    assert report.status == "published"
    assert _choices(roots[0] / "fomod/ModuleConfig.xml") == [
        {"Green": GREEN[1:], "Red": CN_RED[1:], "Blue": CN_BLUE[1:]}[name] for name, _, _ in new
    ]


def test_two_archive_option_matches_need_confirmation_then_choices_follow_files(tmp_path):
    roots = _roots(tmp_path, _installer([BLUE, RED]), _installer([CN_RED, CN_BLUE]))
    report = _run(roots)
    path = roots[0] / "fomod/ModuleConfig.xml"
    assert report.status == "review"
    assert _choices(path) == [BLUE[1:], RED[1:]]
    adopted = [row.decide("use", row.candidates[0]) for row in report.rows if row.needs_review]
    assert len(adopted) == 4
    result = _run(roots, report.resume(adopted))
    assert _choices(path) == [CN_BLUE[1:], CN_RED[1:]]
    assert not any(row.reusable for row in result.rows)


def test_same_action_does_not_break_ties_by_position(tmp_path):
    new = _installer([RED, ("Red", "Crimson", "Select crimson")])
    old = _installer([CN_RED, ("Red", "深红", "选择深红色")])
    report = _run(_roots(tmp_path, new, old, new))
    conflicts = [row for row in report.rows if row.needs_review]
    assert len(conflicts) == 4
    assert all(row.source == "conflict" and not row.translation and not row.identity for row in conflicts)


def test_changed_description_requires_review_but_name_can_be_inherited(tmp_path):
    roots = _roots(tmp_path, _installer([("Red", "Red", "Select orange")]), _installer([CN_RED]), _installer([RED]))
    report = _run(roots)
    rows = {r.original: r for r in report.rows}
    assert rows["Red"].source == "old"
    changed = rows["Select orange"]
    assert changed.source == "changed" and not changed.translation
    _run(roots, report.resume([changed.decide("use", "选择橙色")]))
    assert _choices(roots[0] / "fomod/ModuleConfig.xml") == [("红色", "选择橙色")]


def test_missing_description_in_duplicate_option_does_not_make_another_description_unique(tmp_path):
    duplicate = ("Red", "Crimson", "")
    baseline = _installer([RED, duplicate])
    old = _installer([CN_RED, duplicate])
    report = _run(_roots(tmp_path, _installer([RED]), old, baseline))
    description = next(row for row in report.rows if row.original == "Select red")
    assert description.source == "conflict" and not description.translation


def test_document_roles_exclude_unknown_extensions_and_author():
    info = parse_fomod_xml(
        b'<fomod xmlns:x="urn:vendor"><Name>A</Name><Author>D</Author><Description>Details</Description>'
        b"<x:Name>B</x:Name><Version>3</Version><unknown><name>C</name></unknown></fomod>"
    )
    assert [v.text for v in info.values] == ["A", "Details"]
    xml = parse_fomod_xml(
        b'<config xmlns:x="urn:vendor"><moduleName>Title</moduleName><x:description>hidden</x:description>'
        b'<plugin name="unexpected"/><extension><installStep name="outside"/></extension></config>'
    )
    assert [v.text for v in xml.values] == ["Title"]


def test_different_historical_versions_require_confirmation(tmp_path):
    roots = _roots(tmp_path, _installer([RED]), _installer([CN_RED]), _installer([RED]))
    for version, root in enumerate(roots[1:], 1):
        (root / "fomod/info.xml").write_text(f"<fomod><Version>{version}</Version></fomod>", encoding="utf-8")
    report = _run(roots)
    assert report.notices and report.status == "review"
    assert any(row.original == "Red" and row.source == "inferred" for row in report.rows)


def test_installer_archive_reopens_with_translations_on_correct_files(tmp_path):
    for name, options in (("new", [BLUE, GREEN, RED]), ("old", [CN_RED, CN_BLUE]), ("original", [RED, BLUE])):
        with zipfile.ZipFile(tmp_path / f"{name}.zip", "w") as archive:
            archive.writestr("fomod/ModuleConfig.xml", _installer(options))
    target = tmp_path / "result.zip"
    FomodPipeline().run(
        str(tmp_path / "new.zip"),
        str(target),
        old_archive=str(tmp_path / "old.zip"),
        old_original_archive=str(tmp_path / "original.zip"),
        target_lang="zh_CN",
        ai_enabled=False,
        options=ReviewOptions(scope="xml"),
        work_dir=str(tmp_path / "work"),
    )
    with zipfile.ZipFile(target) as bundle:
        doc = ET.fromstring(bundle.read("fomod/ModuleConfig.xml"))
    assert [
        (e.get("name"), e.findtext("description"), e.find("files/file").get("source")) for e in doc.iter("plugin")
    ] == [
        ("蓝色", "选择蓝色", "Blue.esp"),
        ("Green", "Select green", "Green.esp"),
        ("红色", "选择红色", "Red.esp"),
    ]
