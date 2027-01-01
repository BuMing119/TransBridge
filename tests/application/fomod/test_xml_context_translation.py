"""FOMOD XML batching, protected syntax, partial results and retry boundaries."""

import json
from threading import Event
import xml.etree.ElementTree as ET

import pytest

from transbridge.application.fomod.review import ReviewOptions, ReviewSession
from transbridge.application.tasks import TaskCancelled
from transbridge.fomod.xml_candidates import prepare_xml
from transbridge.fomod.xml_fidelity import FomodXmlError
from transbridge.fomod.xml_translation import valid_translation


class Client:
    def __init__(self, respond):
        self.respond = respond
        self.calls = []

    def chat(self, messages):
        self.calls.append(messages)
        return json.dumps(self.respond(json.loads(messages[-1]["content"])["fields"]))


def _xml(path, text):
    path.mkdir(exist_ok=True)
    file = path / "ModuleConfig.xml"
    file.write_text(text, encoding="utf-8")
    return file


def _run(path, client, *, options=ReviewOptions(), cancellation=None, locale="zh_CN"):
    session = ReviewSession(options)
    prepare_xml(path, None, None, review=session, llm=client, target_locale=locale, cancellation=cancellation)
    return session.report()


def test_batched_response_is_scoped_and_order_independent(tmp_path):
    xml = _xml(
        tmp_path,
        '<config><installSteps><installStep name="Choose"><optionalFileGroups>'
        '<group name="Armor"><plugins><plugin name="Light"><description>Use light armor</description>'
        '<files><file source="armor/Light.esp"/></files></plugin><plugin name="Heavy"/><plugin name="Heavy"/>'
        '</plugins></group><group name="Magic"><plugins><plugin name="Light"/></plugins></group>'
        "</optionalFileGroups></installStep></installSteps></config>",
    )

    def answer(fields):
        return [
            {"id": field["id"], "translation": "轻甲" if "Armor" in field["context"] else "照明"}
            if field["original"] == "Light"
            else {"id": field["id"], "translation": "译" + field["original"]}
            for field in reversed(fields)
        ]

    client = Client(answer)
    report = _run(tmp_path, client)
    assert len(report.rows) == 8 and all(row.source == "ai" for row in report.rows)
    assert [x.get("name") for x in ET.parse(xml).iter("plugin")] == ["轻甲", "译Heavy", "译Heavy", "照明"]
    armor = json.loads(client.calls[1][-1]["content"])
    assert "zh_CN" in client.calls[1][0]["content"]
    assert len(armor["fields"]) == 4
    assert armor["siblings"] == ["Light", "Heavy", "Heavy"]
    assert armor["fields"][1]["files"] == ["Light.esp"]
    assert "Magic" not in str(armor)
    assert "Armor" not in client.calls[2][-1]["content"]


def test_bad_ids_and_unsafe_values_do_not_discard_success_and_retry_only_failures(tmp_path):
    text = "<fomod><Name>Armor</Name><Description>Open %s</Description></fomod>"
    xml = tmp_path / "info.xml"
    xml.write_text(text, encoding="utf-8")
    client = Client(
        lambda _: [
            {"id": 0, "translation": "护甲"},
            {"id": 1, "translation": "打开"},
            {"id": 100, "translation": "额外"},
        ]
    )
    report = _run(tmp_path, client)
    assert [r.source for r in report.rows] == ["ai", "failed"]
    assert ET.parse(xml).findtext("Name") == "护甲"
    assert ET.parse(xml).findtext("Description") == "Open %s"
    xml.write_text(text, encoding="utf-8")
    retry = Client(lambda _: [{"id": 0, "translation": "打开 %s"}])
    result = _run(tmp_path, retry, options=report.resume(retry_failed=True))
    fields = json.loads(retry.calls[0][-1]["content"])["fields"]
    assert [field["original"] for field in fields] == ["Open %s"]
    assert [r.translation for r in result.rows] == ["护甲", "打开 %s"]
    assert xml.read_text(encoding="utf-8") == text  # Review requested before publication.
    published = _run(tmp_path, None, options=result.resume())
    assert published.status == "published"
    assert ET.parse(xml).findtext("Description") == "打开 %s"


@pytest.mark.parametrize("response", [[], [{"id": 0, "translation": "a"}, {"id": 0, "translation": "b"}], None])
def test_bad_or_duplicate_response_is_not_a_translation(tmp_path, response):
    xml = _xml(tmp_path, "<config><moduleName>Red</moduleName></config>")
    result = _run(tmp_path, Client(lambda _: response))
    assert result.rows[0].source == "failed"
    assert ET.parse(xml).findtext("moduleName") == "Red"


@pytest.mark.parametrize(
    "before,after",
    [
        ("Patch.esp available", "补丁.esp 可用"),
        ("Select {name}", "选择 {other}"),
        ("A\nB", "甲乙"),
        ("<b>Welcome</b>", "欢迎"),
        ("Hello", "你好\x00"),
    ],
)
def test_bad_tokens_and_non_xml_characters_are_rejected(before, after):
    assert not valid_translation(before, after)


def test_analysis_cdata_and_preview_paths_are_local(tmp_path):
    folder = tmp_path / "fomod"
    xml = _xml(folder, '<config><moduleName>Armor</moduleName><moduleImage path="banner.png"/></config>')
    (folder / "banner.png").write_bytes(b"preview")
    client = Client(lambda _: pytest.fail("Unexpected AI request"))
    report = _run(tmp_path, client, options=ReviewOptions(analyze_only=True))
    assert report.images == {"fomod/banner.png": b"preview"}
    assert report.rows[0].image == "fomod/banner.png"
    raw = b'<config><moduleName><![CDATA[Armor]]></moduleName><moduleImage path="../banner.png"/></config>'
    xml.write_bytes(raw)
    (tmp_path / "banner.png").write_bytes(b"private")
    result = _run(tmp_path, client)
    assert result.rows[0].source == "skipped"
    assert not result.images and xml.read_bytes() == raw


def test_provider_unavailable_marks_remaining_and_internal_errors_are_fatal(tmp_path):
    xml = _xml(
        tmp_path, '<config><moduleName>Name</moduleName><installSteps><installStep name="A"/></installSteps></config>'
    )

    def offline(fields):
        raise ConnectionError("disconnected")

    client = Client(offline)
    result = _run(tmp_path, client)
    assert len(client.calls) == 1
    assert [r.source for r in result.rows] == ["failed", "failed"]
    assert ET.parse(xml).findtext("moduleName") == "Name"
    with pytest.raises(KeyError):
        _run(tmp_path, Client(lambda fields: fields[0]["missing"]))


def test_cancel_after_model_response_does_not_apply_partial_output(tmp_path):
    xml = _xml(tmp_path, "<config><moduleName>Title</moduleName></config>")
    event = Event()

    def cancel(fields):
        event.set()
        return [{"id": 0, "translation": "标题"}]

    with pytest.raises(TaskCancelled):
        _run(tmp_path, Client(cancel), cancellation=event)
    assert ET.parse(xml).findtext("moduleName") == "Title"


def test_external_edit_before_xml_commit_prevents_overwrite(tmp_path):
    xml = _xml(tmp_path, "<config><moduleName>Title</moduleName></config>")

    def change(fields):
        xml.write_bytes(b"<config/>")
        return [{"id": 0, "translation": "标题"}]

    with pytest.raises(FomodXmlError, match="changed before write"):
        _run(tmp_path, Client(change))
    assert xml.read_bytes() == b"<config/>"
