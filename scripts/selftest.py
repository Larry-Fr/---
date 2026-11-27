#!/usr/bin/env python3
"""Deterministic adversarial regression tests for paper2cn-evidence.

All linguistic fixtures are synthetic regression inputs, not official cases or
translation-quality benchmarks. Run: python scripts/selftest.py
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import tempfile
from pathlib import Path

import littrans as lt
import pdf_layout as pl


FAILURES: list[str] = []
TESTS = 0


def check(condition: bool, name: str, detail: str = "") -> None:
    global TESTS
    TESTS += 1
    if not condition:
        FAILURES.append(name + ((": " + detail) if detail else ""))


def sentence(sid: str, text: str, **kwargs) -> dict:
    return {"id": sid, "sentence_id": sid, "paragraph_id": "P00001",
            "locator": kwargs.pop("locator", "test:p[1]"),
            "xml_locator": kwargs.pop("xml_locator", "test:p[1]"),
            "page_start": 1, "page_end": 1, "printed_page": None,
            "section": "Test", "role": "body", "source_text": text,
            "requires_manual_segmentation": False, "subsentence_count": 1, **kwargs}


def translation(sid: str, target: str, status: str = "translated", **kwargs) -> dict:
    return {"sentence_id": sid, "target_text": target, "status": status, **kwargs}


def run_audit(tmp: Path, sentences: list[dict], translations: list[dict],
              terms: list[dict], scope_ids: list[str] | None = None,
              review_rows: list[dict] | None = None,
              resolutions: list[dict] | None = None,
              source_extra: dict | None = None) -> dict:
    source = {"sentences": sentences, "scope_manifest": None, **(source_extra or {})}
    if scope_ids is not None:
        source["scope_manifest"] = {"expected_sentence_ids": scope_ids,
                                    "coverage_basis": "external_expected_sentence_ids",
                                    "coverage_is_independent_contract": True}
    source["extraction_sha256"] = lt.extraction_fingerprint(source)
    lt.write_json(tmp / "source.json", source)
    lt.write_jsonl(tmp / "translations.jsonl", translations)
    lt.write_json(tmp / "terms.json", {"status": "locked", "allow_empty": not terms, "terms": terms})
    if review_rows is None:
        review_rows = [{"sentence_id": s["id"], "back_checked": True,
                        "semantic_roles_checked": True} for s in sentences]
    lt.write_json(tmp / "review.json", {"extraction_sha256": source["extraction_sha256"],
                                       "sentence_reviews": review_rows, "resolutions": resolutions or []})
    args = argparse.Namespace(source=str(tmp / "source.json"),
                              translations=str(tmp / "translations.jsonl"),
                              terminology=str(tmp / "terms.json"), scope=None,
                              review=str(tmp / "review.json"), out=str(tmp / "audit.json"))
    with contextlib.redirect_stdout(io.StringIO()):
        lt.cmd_audit(args)
    return lt.read_json(tmp / "audit.json")


def main() -> int:
    pieces = lt.sentence_spans(
        "Figure 1: This is one. See https://example.org/a_b for details. "
        "Next sentence! 中文一句。中文二句？")
    check(len(pieces) == 5, "mixed sentence segmentation", repr(pieces))
    marked = lt.markup_scripts("https://example.org/foo_bar learning_rate file_name d_model x_i")
    check("foo_bar" in marked and "learning_rate" in marked and "file_name" in marked,
          "URL and snake_case preservation", marked)
    check("d<sub>model</sub>" in marked and "x<sub>i</sub>" in marked,
          "explicit math subscript markup", marked)
    chained = lt.markup_scripts("E_a^1")
    check("E<sub>a</sub><sup>1</sup>" in chained, "chained subscript and superscript", chained)
    check(pl.clean_prose(pl.join_visual_lines(["English-", "to-German"])) == "English-to-German",
          "compound hyphen preserved without added space")
    check(pl.clean_prose(pl.join_visual_lines(["state-of-the-", "art"])) == "state-of-the-art",
          "multi-part compound hyphen preserved")
    check(pl.clean_prose(pl.join_visual_lines(["neural-", "network"])) == "neural-network"
          and pl.clean_prose(pl.join_visual_lines(["well-", "known"])) == "well-known",
          "line-end lexical hyphens preserved conservatively")
    check(pl.clean_prose("ﬁne ﬀort ﬂow ﬃx") == "fine ffort flow ffix",
          "PDF ligatures normalized")
    check(pl.join_visual_lines(["classi-", "fication"]) == "classification"
          and pl.join_visual_lines(["re-", "finement"]) == "refinement"
          and pl.join_visual_lines(["well-", "known"]) == "well-known",
          "whitelist-only wrap hyphen repair preserves unknown compounds")

    def span_run(text, left, top, width, height, size):
        return {"raw": text, "plain": text, "bbox": [left, top, left + width, top + height],
                "size": size, "family": "", "leading_space": False, "trailing_space": False}
    chemical = pl._render_span_line(None, [span_run("H", 0, 0, 10, 12, 12),
                                            span_run("2", 10, 4, 5, 9, 8),
                                            span_run("O", 15, 0, 10, 12, 12)])
    check(chemical == "H<sub>2</sub>O", "span-level intra-word subscript", chemical)
    energy = pl._render_span_line(None, [span_run("mc", 0, 0, 20, 12, 12),
                                          span_run("2", 20, -4, 5, 9, 8)])
    check(energy == "mc<sup>2</sup>", "span-level intra-word superscript", energy)
    flat_date = pl._render_span_line(None, [span_run("10", 0, 0, 15, 12, 12),
                                             span_run("Dec", 18, 0, 20, 12, 12),
                                             span_run("2015", 41, 0, 25, 12, 12)])
    check(flat_date == "10 Dec 2015", "same-size date is not a superscript", flat_date)
    fraction = pl._render_span_line(None, [span_run("by", 0, 0, 20, 12, 12),
                                            span_run("α", 22, -4, 5, 9, 8),
                                            span_run("r", 22, 6, 5, 9, 8)])
    check(fraction == "by α/r", "stacked fraction is not flattened to sub/sup", fraction)
    asymmetric = pl._render_span_line(None, [span_run("by", 0, 0, 20, 12, 12),
                                              span_run("r", 22, 6, 10, 9, 8),
                                              span_run("α", 24, -4, 5, 9, 8)])
    check(asymmetric == "by α/r", "wide left-shifted denominator retains vertical fraction order", asymmetric)
    fraction_runs = [{"fraction_separator": True}]
    check(pl.span_character_match("prefix αr", "prefix α/r", fraction_runs)
          and not pl.span_character_match("prefix αr", "prefix α/r/", fraction_runs),
          "fraction fallback permits only the explicitly inserted slash")

    conversion = lt.number_issue(
        "The model has 19.6 billion parameters and 3.6 billion operations.",
        "该模型有196亿个参数和36亿次操作。")
    check(conversion is None, "billion to 亿 conversion", repr(conversion))
    swap = lt.number_issue("A is 2.3× and B is 3×.", "A 是 3×，B 是 2.3×。")
    check(swap and swap["code"] == "number_binding_delta" and swap["severity"] == "error",
          "same-unit number swap detection", repr(swap))
    sign = lt.number_issue("The change is -5%.", "变化为 5%。")
    check(sign and sign["code"] == "number_delta", "numeric sign flip detection", repr(sign))
    unicode_word_sign = lt.number_issue("The change was −five %.", "变化为 5%。")
    check(unicode_word_sign and unicode_word_sign["code"] == "number_delta",
          "Unicode minus on English number word", repr(unicode_word_sign))
    marker = lt.number_issue("The increase is 5%.", "增幅为 5 倍。")
    check(marker and marker["code"] == "number_marker_delta", "numeric marker flip detection", repr(marker))
    range_ok = lt.number_issue("The range is 2-3.", "范围是 2 至 3。")
    check(range_ok is None, "numeric range normalization", repr(range_ok))
    terminal_delta = lt.number_issue("The value is 5.", "数值为 6。")
    check(terminal_delta and terminal_delta["code"] == "number_delta", "sentence-terminal number checked", repr(terminal_delta))
    date = lt.number_issue("The date is 21 Aug 2026.", "日期是2026年8月21日。")
    check(date is None, "English/Chinese date normalization", repr(date))
    reordered = lt.number_issue("At 300 °C, the material has area 120 m² [2].",
                                "在 300 °C 下，该材料的面积为 120 m² [2]。")
    check(reordered is None, "natural numeric reordering accepted", repr(reordered))
    number_words = lt.number_issue("The model uses eight GPUs for three rounds.",
                                   "模型使用 8 块 GPU 进行三轮。")
    check(number_words is None, "English and Chinese unit-bearing number words", repr(number_words))
    consecutive = lt.number_issue("Polishing uses three consecutive rounds.", "抛光使用连续三轮。")
    check(consecutive is None, "adjective between number word and unit", repr(consecutive))
    next_round = lt.number_issue("The tool is used in another round.", "该工具用于下一轮。")
    check(next_round is None, "下一轮 is ordinal discourse, not an added quantity", repr(next_round))
    for source_digits in ("300,000", "300 000", "300k"):
        thousands = lt.number_issue(f"Training uses {source_digits} steps.", "训练使用 30 万步。")
        check(thousands is None, f"thousands normalization: {source_digits}", repr(thousands))
    binding_swap = lt.number_issue("The area is 120 m² at 300 °C.",
                                   "在 120 °C 下，面积为 300 m²。")
    check(binding_swap and binding_swap["code"] == "number_binding_delta",
          "same-sequence value-unit swap detected", repr(binding_swap))
    discourse_numbers = lt.number_issue("We propose a simple architecture.",
                                        "我们提出一种新的简单架构。")
    check(discourse_numbers is None, "Chinese indefinite 一种 is not a hard numeric mismatch", repr(discourse_numbers))
    ordinal = lt.number_issue("This is the first result.", "这是第 1 个结果。")
    check(ordinal is None, "English/Chinese ordinal normalization", repr(ordinal))
    check(lt.localized_crossrefs("See Eq. (2).") == lt.target_crossrefs("见式（2）。"),
          "full-width equation cross-reference accepted")
    check(lt.author_year_citations("Smith et al., 2020") == lt.author_year_citations("Smith 等，2020"),
          "Chinese et al. author-year citation accepted")
    dense_terms = lt.language_issue(
        sentence("S000009", "This is a sufficiently long English source sentence comparing language models on standard benchmarks."),
        "我们在 GLUE 和 SQuAD 上系统比较了 BERT、RoBERTa 与 XLNet 的性能表现。")
    check(dense_terms is None, "Chinese prose with dense English model names accepted", repr(dense_terms))
    technical_terms = lt.language_issue(
        sentence("S000010", "English-to-German uses https://example.org/a_b and the well-known method."),
        "English-to-German 与 https://example.org/a_b 以及 well-known。")
    check(technical_terms is None, "short Chinese sentence with preserved URL and compounds accepted", repr(technical_terms))
    neg = lt.negation_issue("QST does not increase inference latency.", "QST 会增加推理延迟。")
    check(neg and neg["code"] == "negation_missing", "negation flip detection", repr(neg))
    neg_ok = lt.negation_issue("QST does not increase inference latency.", "QST 不会增加推理延迟。")
    check(neg_ok is None, "correct negation accepted", repr(neg_ok))
    neg_no = lt.negation_issue("Supported under Agreement No. HR00112490488.",
                               "在协议编号 HR00112490488 下获得支持。")
    check(neg_no is None, "document number abbreviation is not negation", repr(neg_no))
    check(lt.term_pattern("credible interval").search("Credible intervals differ") is not None,
          "plural term matching")
    lang = lt.language_issue(sentence("S000001", "This is a sufficiently long English sentence used to test whether a translation actually contains Chinese."),
                             "This is a sufficiently long English sentence used to test whether a translation actually contains Chinese. 的")
    check(lang and lang["code"] == "language_ratio", "English-plus-one-CJK detection", repr(lang))

    sentences = [
        sentence("S000001", "Credible intervals differ from confidence intervals and do not increase cost by 2.3×."),
        sentence("S000002", "Figure 3 shows H<sub>2</sub>O."),
    ]
    good = [
        translation("S000001", "可信区间不同于置信区间，并且不会使成本增加至 2.3×。"),
        translation("S000002", "图 3 显示了 H<sub>2</sub>O。"),
    ]
    terms = [
        {"source": "credible interval", "target": "可信区间", "aliases": ["credible intervals"], "forbidden_target": ["置信区间"]},
        {"source": "confidence interval", "target": "置信区间", "aliases": [], "forbidden_target": ["可信区间"]},
    ]
    with tempfile.TemporaryDirectory(prefix="paper2cn-selftest-") as directory:
        tmp = Path(directory)
        good_audit = run_audit(tmp / "good", sentences, good, terms)
        summary = good_audit["summary"]
        check(summary["mechanical_checks_passed"] and summary["semantic_review_complete"],
              "correct fixture passes mechanical and semantic attestation", json.dumps(summary, ensure_ascii=False))
        check(summary["coverage"] == 1.0 and summary["ready_to_finalize"],
              "complete fixture ready to finalize", json.dumps(summary, ensure_ascii=False))
        check(not any(i["code"] == "cross_reference_delta" for i in good_audit["issues"]),
              "localized Figure/图 cross-reference accepted")

        bad = [
            translation("S000001", "置信区间不同于置信区间，并且会使成本增加至 3×。"),
            translation("S000002", "显示了 H2O。"),
        ]
        bad_audit = run_audit(tmp / "bad", sentences, bad, terms)
        codes = {i["code"] for i in bad_audit["issues"]}
        for expected in ("negation_missing", "number_delta", "term_inconsistent",
                         "forbidden_term_target", "sub_delta", "cross_reference_delta"):
            check(expected in codes, f"adversarial audit catches {expected}", repr(sorted(codes)))
        check(not bad_audit["summary"]["mechanical_checks_passed"], "bad fixture not mechanically green")

        panel_sentences = [sentence("S000001", "Panel (<b>A2</b>) shows the fit.", role="caption", locator="fig:g001/caption/p[1]"),
                           sentence("S000002", "Panel (B1) shows the residual.", role="caption", locator="fig:g001/caption/p[1]")]
        panel_drop = run_audit(tmp / "panel-drop", panel_sentences,
                               [translation("S000001", "面板 (A2) 显示拟合结果。"),
                                translation("S000002", "面板显示残差。")], terms)
        panel_moved = run_audit(tmp / "panel-moved", panel_sentences,
                                [translation("S000001", "面板 (A2) 显示拟合结果。"),
                                 translation("S000002", "面板 (A2)(B1) 显示残差。")], terms)
        check("panel_label_delta" in {i["code"] for i in panel_drop["issues"]},
              "dropped caption panel label is a hard error")
        check(any(i["code"] == "panel_label_delta" and "extra=['A2']" in i["detail"]
                  for i in panel_moved["issues"]),
              "panel label moved into a neighbouring caption is detected")

        scope_sentence = [sentence("S000001", "The method does not increase cost but reduces latency.")]
        swapped = run_audit(tmp / "negation-scope", scope_sentence,
                            [translation("S000001", "该方法增加成本，但不减少延迟。")], terms)
        check("negation_scope_delta" in {i["code"] for i in swapped["issues"]},
              "negation scope swap is detected cross-lingually")
        waivers = [{"issue_id": i["issue_id"], "resolution": "Attempted narrative waiver with enough characters.",
                    "evidence": {"fixture": "adversarial"}, "reviewed_by": "selftest"} for i in bad_audit["issues"]]
        waived_bad = run_audit(tmp / "bad-waived", sentences, bad, terms, resolutions=waivers)
        check(not waived_bad["summary"]["mechanical_checks_passed"]
              and all(i["status"] == "open" for i in waived_bad["issues"] if i["severity"] == "error"),
              "hard terminology/semantic errors cannot be waived")

        uncertain = run_audit(tmp / "uncertain", sentences[:1],
                              [translation("S000001", "", status="uncertain", uncertainty=None)], terms)
        check("uncertainty_reason_missing" in {i["code"] for i in uncertain["issues"]},
              "uncertain without reason rejected")
        check(uncertain["summary"]["coverage"] == 0, "uncertain does not inflate coverage")

        scoped = run_audit(tmp / "scope", sentences + [sentence("S000003", "Out of scope.")],
                           good, terms, scope_ids=["S000001", "S000002"])
        check(scoped["summary"]["scope_expected_count"] == 2 and scoped["summary"]["coverage"] == 1.0,
              "external scope denominator", json.dumps(scoped["summary"], ensure_ascii=False))
        partial = run_audit(tmp / "partial", sentences + [sentence("S000003", "Out of scope.")],
                            good[:1], terms, scope_ids=["S000001", "S000002"])
        check(partial["summary"]["coverage"] == 0.5 and "missing_translation" in {i["code"] for i in partial["issues"]},
              "partial scope coverage is honest")

        no_review = run_audit(tmp / "no-review", sentences, good, terms, review_rows=[])
        check(no_review["summary"]["mechanical_checks_passed"] and not no_review["summary"]["semantic_review_complete"]
              and not no_review["summary"]["ready_to_finalize"],
              "mechanical pass does not replace semantic review")
        stale_semantic = run_audit(tmp / "stale-semantic", sentences, good, terms)
        stale_review_path = tmp / "stale-semantic" / "review.json"
        stale_review = lt.read_json(stale_review_path)
        stale_review["extraction_sha256"] = "stale-review-from-another-source"
        lt.write_json(stale_review_path, stale_review)
        # Reuse the API directly with the deliberately mismatched review.
        bound, missing_bound, binding_error = lt.semantic_review_status(
            ["S000001", "S000002"], stale_review, {s["id"]: s for s in sentences},
            lt.read_json(tmp / "stale-semantic" / "source.json"))
        check(not bound and binding_error and len(missing_bound) == 2,
              "semantic review from another extraction is rejected")
        signals = run_audit(tmp / "signals", sentences, good, terms,
                            source_extra={"low_text_pages": [1],
                                          "extraction_stats": {"unsupported_containers": [{"tag": "speech", "locator": "body", "characters": 40}]}})
        signal_codes = {i["code"] for i in signals["issues"]}
        check("low_text_pages_unreviewed" in signal_codes and "unsupported_jats_containers" in signal_codes,
              "known extraction-loss signals reach audit")
        missing_status_record = {"sentence_id": "S000001", "target_text": "可信区间不同于置信区间，并且不会使成本增加至 2.3×。"}
        missing_status = run_audit(tmp / "missing-status", sentences[:1], [missing_status_record], terms)
        check("missing_status" in {i["code"] for i in missing_status["issues"]},
              "missing translation status is not inferred inconsistently")
        array_path = tmp / "array.jsonl"
        array_path.write_text('[{"sentence_id":"S000001"}]', encoding="utf-8")
        duplicate_path = tmp / "duplicate.jsonl"
        duplicate_path.write_text('{"sentence_id":"S000001"}\n{"sentence_id":"S000001"}\n', encoding="utf-8")
        friendly_errors = []
        for bad_path in (array_path, duplicate_path):
            try:
                lt.read_jsonl(bad_path)
            except ValueError as exc:
                friendly_errors.append(str(exc))
        check(any("JSONL objects, not a JSON array" in message for message in friendly_errors)
              and any("line 2" in message and "line 1" in message for message in friendly_errors),
              "JSON array and duplicate IDs produce actionable errors", repr(friendly_errors))
        empty_terms_path = tmp / "empty-terms.json"
        lt.write_json(empty_terms_path, {"status": "locked", "terms": []})
        try:
            lt.load_terminology(empty_terms_path)
            empty_rejected = False
        except ValueError:
            empty_rejected = True
        lt.write_json(empty_terms_path, {"status": "locked", "allow_empty": True, "terms": []})
        check(empty_rejected and lt.load_terminology(empty_terms_path)["terms"] == [],
              "empty glossary requires explicit allow_empty")

        inline_source = sentence("S000001", "<i>Transformer</i> uses <i>beta <sub>2</sub></i> and <b>bold text</b>.")
        inline_good = "<i>Transformer</i> 使用 <i>β <sub>2</sub></i> 和 <b>粗体文本</b>。"
        inline_ok = run_audit(tmp / "inline-ok", [inline_source], [translation("S000001", inline_good)], [])
        check(not any(i["code"].startswith("inline_markup") for i in inline_ok["issues"]),
              "translated bold/italic content with preserved structure passes", repr(inline_ok["issues"]))
        moved = run_audit(tmp / "inline-moved", [inline_source], [translation(
            "S000001", "Transformer<i>模型</i> 使用 <i>β <sub>2</sub></i> 和 <b>粗体文本</b>。")], [])
        check("inline_markup_anchor_delta" in {i["code"] for i in moved["issues"]},
              "preserved italic anchor moved outside its tag is rejected")
        flattened = run_audit(tmp / "inline-flattened", [inline_source], [translation(
            "S000001", "<i>Transformer</i> 使用 <i>β</i> <sub>2</sub> 和 <b>粗体文本</b>。")], [])
        check("inline_markup_delta" in {i["code"] for i in flattened["issues"]},
              "flattened inline nesting is rejected")
        unclosed = run_audit(tmp / "inline-unclosed", [inline_source], [translation(
            "S000001", "<i>Transformer</i> 使用 <i>β <sub>2</sub></i> 和 <b>粗体文本。")], [])
        check("inline_markup_malformed" in {i["code"] for i in unclosed["issues"]},
              "unclosed inline tag is rejected")
        check(lt.inline_anchor_issue("The <i>method</i> is named method.", "该<i>方法</i>的代码标识为 method。") is None,
              "translated italic occurrence is not confused with a separate source identifier")
        formula_structure, _, formula_errors = lt.inline_structure(
            "<inline-formula><tex-math>E = mc^2</tex-math></inline-formula>")
        check([item[0] for item in formula_structure] == ["inline-formula", "tex-math"] and not formula_errors,
              "inline-formula tag name is not parsed as italic", repr(formula_structure))
        _, _, closing_errors = lt.inline_structure("<i>x</i garbage>")
        check(closing_errors, "attributes on closing inline tags are rejected")
        post_source = sentence("S000001", "Appendix prose that must be translated.", role="reference",
                               content_region="post_reference")
        post_audit = run_audit(tmp / "post-reference", [post_source],
                               [translation("S000001", "", status="retained_source")], [],
                               source_extra={"retention_policy": {"post_reference_retained_sentence_ids": ["S000001"]}})
        check("post_reference_auto_retention" in {i["code"] for i in post_audit["issues"]}
              and not post_audit["summary"]["ready_to_finalize"],
              "post-reference automatic retention is a hard delivery error")

        long_text = ("First " + "word " * 70 + "end. ") + ("Second " + "word " * 70 + "end.")
        long_source = sentence("S000001", long_text, requires_manual_segmentation=True)
        long_audit = run_audit(tmp / "long", [long_source], [translation("S000001", "词语 " * 160)], [])
        check("subsentence_coverage_unverified" in {i["code"] for i in long_audit["issues"]},
              "long record requires subsentence map")
        actual_units = lt.source_units(long_source)
        exact_map = [{"source_unit_id": u["unit_id"], "target_unit": "对应中文分句。"} for u in actual_units]
        exact_audit = run_audit(tmp / "long-exact", [long_source],
                                [translation("S000001", "词语 " * 160, subsentence_map=exact_map)], [])
        check("subsentence_coverage_unverified" not in {i["code"] for i in exact_audit["issues"]},
              "exact long-record unit map accepted")
        fake_map = [{"source_unit_id": actual_units[0]["unit_id"], "target_unit": "伪造映射。"},
                    {"source_unit_id": "S000001:U99", "target_unit": "伪造映射。"}]
        fake_audit = run_audit(tmp / "long-fake", [long_source],
                               [translation("S000001", "词语 " * 160, subsentence_map=fake_map)], [])
        check("subsentence_coverage_unverified" in {i["code"] for i in fake_audit["issues"]},
              "fabricated long-record unit IDs rejected")

        case = {"case_id": "synthetic-case", "output_contract": {
            "required": ["case_id", "translations", "sources", "custom_field"]}}
        ready_result, unresolved = lt.build_result(
            {"sentences": sentences, "source_file": "synthetic.txt", "source_sha256": "abc", "article_metadata": {}},
            good, {"status": "locked", "terms": terms}, {"sentence_reviews": []}, case,
            good_audit, None, {"custom_field": "task-supplied-value"})
        check(not unresolved and ready_result["custom_field"] == "task-supplied-value"
              and ready_result["status"] == "complete" and ready_result["case_id"] == "synthetic-case",
              "contract fields and custom values retained", repr(unresolved))
        check(all(key not in ready_result for key in ("translation", "sentences", "glossary", "review", "audit")),
              "default result omits duplicate large-object aliases")
        alias_case = {"output_contract": {"required": ["translation", "audit"]}}
        alias_result, alias_unresolved = lt.build_result(
            {"sentences": sentences, "article_metadata": {}}, good,
            {"status": "locked", "terms": terms}, {}, alias_case, good_audit, None)
        check(not alias_unresolved and "translation" in alias_result
              and "issues" not in alias_result["audit"],
              "contract-only aliases retained with summary-only audit")
        try:
            lt.build_result({"sentences": sentences, "article_metadata": {}}, good,
                            {"status": "locked", "terms": terms}, {}, case, good_audit, None,
                            {"status": "complete"})
            override_rejected = False
        except ValueError:
            override_rejected = True
        check(override_rejected, "generated status cannot be overridden")
        _, optional_required = lt.output_contract_from_case({"output_contract": {
            "type": "object", "properties": {"optional_note": {"type": "string"}}, "required": []}})
        check(optional_required == [], "explicit empty JSON Schema required list honored")

        stale_work = tmp / "stale-finalize"
        stale_work.mkdir(parents=True)
        stale_source = {"sentences": sentences, "source_file": "synthetic.txt", "source_sha256": "abc",
                        "article_metadata": {}, "scope_manifest": None}
        lt.write_json(stale_work / "source.json", stale_source)
        lt.write_jsonl(stale_work / "translations.jsonl", [])
        lt.write_json(stale_work / "terminology.json", {"status": "locked", "terms": terms})
        lt.write_json(stale_work / "review.json", {"sentence_reviews": []})
        lt.write_json(stale_work / "audit.json", {"summary": {"ready_to_finalize": True}})
        stale_case_path = stale_work / "case.json"
        lt.write_json(stale_case_path, {"case_id": "stale-case", "output_contract": {"required": ["case_id", "translations"]}})
        stale_args = argparse.Namespace(source=str(stale_work / "source.json"), translations=None,
                                        terminology=None, review=None, case=str(stale_case_path),
                                        audit=None, scope=None, out=None, values=None, allow_partial=False)
        with contextlib.redirect_stdout(io.StringIO()):
            stale_rc = lt.cmd_build(stale_args, strict=True)
        stale_result = lt.read_json(stale_work / "output" / "result.json")
        check(stale_rc == 2 and stale_result["status"] == "partial"
              and lt.read_json(stale_work / "audit.json")["summary"]["coverage"] == 0,
              "stale green audit cannot finalize empty translations")

        uncertain_path = stale_work / "uncertain.md"
        uncertain_args = argparse.Namespace(source=str(stale_work / "source.json"),
                                            translations=str(stale_work / "uncertain.jsonl"),
                                            out=str(uncertain_path), allow_partial=False)
        lt.write_jsonl(stale_work / "uncertain.jsonl",
                       [translation("S000001", "非空但不确定。", status="uncertain",
                                    uncertainty={"reason": "test", "source_locator": "test:p[1]"}),
                        translation("S000002", "图 3 显示了 H<sub>2</sub>O。")])
        with contextlib.redirect_stdout(io.StringIO()):
            uncertain_rc = lt.cmd_assemble(uncertain_args)
        check(uncertain_rc == 2 and "〔未译〕" in uncertain_path.read_text(encoding="utf-8"),
              "nonempty uncertain record is incomplete in assembly")

    jats_xml = """<?xml version='1.0'?><article><front><article-meta><title-group><article-title>Test</article-title></title-group><article-id pub-id-type='doi'>10.0000/test</article-id></article-meta></front><body><fig id='journal.test.g001'><label>Figure 1</label><caption><p>First sentence with <italic>markup</italic>. Second sentence uses x<sub>i</sub> and <xref rid='journal.test.g001'>Figure 1</xref>.</p></caption></fig></body></article>"""
    with tempfile.TemporaryDirectory(prefix="paper2cn-jats-") as directory:
        path = Path(directory) / "synthetic.xml"
        path.write_text(jats_xml, encoding="utf-8")
        extracted = lt.extract_jats(path)
        records = lt.expand_blocks(extracted["blocks"])
        selected, _, manifest = lt.select_scope(records, {"selectors": ["fig:g001"]})
        check(len(selected) == 3, "JATS label and caption sentence units", repr([r["source_text"] for r in selected]))
        check(all(r["locator"].startswith("fig:journal.test.g001/") for r in selected),
              "JATS structural locators")
        check(any("<sub>i</sub>" in r["source_text"] and "<xref rid=" in r["source_text"] for r in selected),
              "JATS inline semantics retained")
        check(manifest["in_scope_sentence_count"] == 3, "JATS scope manifest")
        _, _, reloaded_manifest = lt.select_scope(records, manifest)
        check(not reloaded_manifest["coverage_is_independent_contract"],
              "resolved structural scope is not promoted to independent contract on reload")
        nested_xml = """<article><body><list><list-item><p>List item sentence.</p></list-item></list><speech><p>Essential spoken statement.</p></speech><floats-group><table-wrap id='t1'><caption><p>Table caption.</p></caption><table><tr><td>Cell text.</td></tr></table></table-wrap></floats-group></body></article>"""
        nested_path = Path(directory) / "nested.xml"
        nested_path.write_text(nested_xml, encoding="utf-8")
        nested_blocks = lt.extract_jats(nested_path)["blocks"]
        check(any(b["role"] == "body" and b["text"] == "List item sentence." for b in nested_blocks),
              "nested JATS list paragraph retained")
        check(any(b["role"] == "table_cell" and b["text"] == "Cell text." for b in nested_blocks),
              "nested JATS floated table cell retained")
        check(any(b["text"] == "Essential spoken statement." for b in nested_blocks),
              "JATS speech paragraph retained")
        unnamed_path = Path(directory) / "unnamed.xml"
        unnamed_path.write_text("<article><body><sec><fig><caption><p>One.</p></caption></fig></sec><sec><fig><caption><p>Two.</p></caption></fig></sec></body></article>", encoding="utf-8")
        unnamed_blocks = lt.extract_jats(unnamed_path)["blocks"]
        unnamed_locators = [b["locator"] for b in unnamed_blocks]
        check(len(unnamed_locators) == len(set(unnamed_locators)) and "fig:unnamed-fig-2/caption/p[1]" in unnamed_locators,
              "unnamed JATS float locators are document-unique")
        title_path = Path(directory) / "caption-title.xml"
        title_path.write_text("<article><body><fig id='journal.g001'><label>Figure 1</label><caption><title>Caption heading.</title><p>Caption body.</p></caption></fig></body></article>", encoding="utf-8")
        title_blocks = lt.extract_jats(title_path)["blocks"]
        check(any(b["role"] == "caption_title" and b["locator"].endswith("/caption/title")
                  and b["text"] == "Caption heading." for b in title_blocks)
              and any(b["text"] == "Caption body." for b in title_blocks),
              "caption title and body are separate retained blocks")
        title_records = lt.expand_blocks(title_blocks)
        caption_selected, _, _ = lt.select_scope(title_records, {"selectors": ["role:caption"]})
        check(len(caption_selected) == 2 and {r["role"] for r in caption_selected} == {"caption", "caption_title"},
              "role:caption includes caption title and body")
        inline_path = Path(directory) / "inline-edges.xml"
        inline_path.write_text("<article><body><p><bold>alpha </bold>gamma <monospace>model_name</monospace> <underline>u</underline> <sc>small</sc> <named-content content-type='gene'>TP53</named-content> <inline-formula><tex-math>E = mc^2</tex-math></inline-formula></p></body></article>", encoding="utf-8")
        inline_text = lt.extract_jats(inline_path)["blocks"][0]["text"]
        check(all(piece in inline_text for piece in ("<b>alpha </b>gamma", "<code>model_name</code>",
                   "<u>u</u>", "<sc>small</sc>", '<span data-type="gene">TP53</span>',
                   "<inline-formula><tex-math>E = mc^2</tex-math></inline-formula>")),
              "JATS edge tags and tag-edge spaces retained", inline_text)
        escaped_path = Path(directory) / "escaped-text.xml"
        escaped_path.write_text("<article><body><p>The test expression is 1 &lt; 2 &gt; 0. Literal &lt;i&gt;tag&lt;/i&gt; text.</p></body></article>", encoding="utf-8")
        escaped_text = lt.extract_jats(escaped_path)["blocks"][0]["text"]
        check("1 &lt; 2 &gt; 0" in escaped_text and "&lt;i&gt;tag&lt;/i&gt;" in escaped_text
              and "1 < 2 > 0" in lt.plain_text(escaped_text)
              and lt.number_issue(escaped_text, "测试表达式为 1 和 0。") is not None,
              "escaped JATS operators remain visible to plain text and numeric audit", escaped_text)
        alternatives_path = Path(directory) / "formula-alternatives.xml"
        alternatives_path.write_text("<article><body><p><inline-formula><alternatives><tex-math>x^2</tex-math><math><mi>x</mi><mn>2</mn></math></alternatives></inline-formula></p></body></article>", encoding="utf-8")
        alternatives_text = lt.extract_jats(alternatives_path)["blocks"][0]["text"]
        check(alternatives_text == "<inline-formula><tex-math>x^2</tex-math></inline-formula>",
              "JATS formula alternatives select TeX without duplicate MathML", alternatives_text)
        table_record = sentence("S000001", "Table 1", locator="table-wrap:pmed-0020124-t001/label",
                                xml_id="pmed-0020124-t001", role="table_label")
        table_selected, _, _ = lt.select_scope([table_record], {"selectors": ["table-wrap:t001"]})
        check(len(table_selected) == 1, "hyphenated JATS table suffix alias")
        bare_table, _, _ = lt.select_scope([table_record], {"selectors": ["t001"]})
        check(len(bare_table) == 1, "bare table alias resolves from actual locator")
        set_path = Path(directory) / "set.xml"
        set_path.write_text("<article-set><article><body><p>One.</p></body></article><article><body><p>Two.</p></body></article></article-set>", encoding="utf-8")
        try:
            lt.extract_jats(set_path)
            set_rejected = False
        except ValueError:
            set_rejected = True
        check(set_rejected, "multi-article article-set rejected explicitly")
        malformed = Path(directory) / "bad-glossary.csv"
        malformed.write_text("source,target\nonlysource,\n", encoding="utf-8")
        try:
            lt.read_glossary(malformed)
            glossary_rejected = False
        except ValueError:
            glossary_rejected = True
        check(glossary_rejected, "malformed glossary row rejected")
        try:
            lt.select_scope(records, {"expected_sentence_ids": [records[0]["id"], records[0]["id"]]})
            duplicates_rejected = False
        except ValueError:
            duplicates_rejected = True
        check(duplicates_rejected, "duplicate external scope IDs rejected")
        ambiguous = [sentence("S000001", "One.", locator="fig:other.g001/label", xml_id="other.g001"),
                     sentence("S000002", "Two.", locator="fig:journal.g001/label", xml_id="journal.g001")]
        try:
            lt.select_scope(ambiguous, {"selectors": ["fig:g001"]})
            alias_rejected = False
        except ValueError:
            alias_rejected = True
        check(alias_rejected, "ambiguous figure suffix alias rejected")

    with tempfile.TemporaryDirectory(prefix="paper2cn-plain-") as directory:
        plain_path = Path(directory) / "input.txt"
        plain_path.write_text("First plain-text sentence. 第二句。", encoding="utf-8")
        plain_args = argparse.Namespace(input=str(plain_path), work=str(Path(directory) / "work"),
                                        case=None, scope=None, glossary=None, output=None,
                                        max_chars=3500, budget=64, deadline=900)
        with contextlib.redirect_stdout(io.StringIO()):
            plain_rc = lt.cmd_prepare(plain_args)
        plain_work = Path(directory) / "work"
        check(plain_rc == 0 and lt.read_json(plain_work / "source.json")["sentence_count"] == 2,
              "plain-text prepare path executes")
        translated_path = Path(directory) / "batch.jsonl"
        lt.write_jsonl(translated_path, [translation("S000001", "第一句。"), translation("S000002", "第二句。")])
        record_args = argparse.Namespace(work=str(plain_work), batch="B0001",
                                         translations=str(translated_path), allow_partial=False, output=None)
        with contextlib.redirect_stdout(io.StringIO()):
            record_rc = lt.cmd_record(record_args)
        refreshed = lt.read_json(plain_work / "output" / "result.json")
        check(record_rc == 0 and [r["target_text"] for r in refreshed["translations"]] == ["第一句。", "第二句。"]
              and refreshed["status"] == "partial", "record refreshes formal result without claiming completion")
        check("translation" not in refreshed and "sentences" not in refreshed,
              "incremental result remains free of duplicate aliases")
        relative_work = Path(directory) / "relative-work"
        relative_args = argparse.Namespace(input=str(plain_path), work=str(relative_work),
                                           case=None, scope=None, glossary=None, output="formal",
                                           max_chars=3500, budget=64, deadline=900,
                                           throughput_threshold=30.0, translate_references=False)
        previous_cwd = os.getcwd()
        try:
            os.chdir(directory)
            with contextlib.redirect_stdout(io.StringIO()):
                lt.cmd_prepare(relative_args)
            relative_result_path = Path(lt.read_json(relative_work / "prepare_summary.json")["result_skeleton"])
            os.chdir("/")
            relative_record_args = argparse.Namespace(work=str(relative_work), batch="B0001",
                                                      translations=str(translated_path), allow_partial=False, output=None)
            with contextlib.redirect_stdout(io.StringIO()):
                lt.cmd_record(relative_record_args)
        finally:
            os.chdir(previous_cwd)
        relative_result = lt.read_json(relative_result_path)
        check(relative_result_path.is_absolute() and relative_result_path == Path(directory) / "formal" / "result.json"
              and relative_result["translations"][0]["target_text"] == "第一句。",
              "record refreshes absolute prepare output across working directories")

    with tempfile.TemporaryDirectory(prefix="paper2cn-retain-") as directory:
        retain_path = Path(directory) / "references.txt"
        retain_path.write_text("First sentence to translate.\n\nReferences\n\nSmith, A. (2020). One title. Another sentence in the same reference block.",
                               encoding="utf-8")
        retain_work = Path(directory) / "work"
        retain_args = argparse.Namespace(input=str(retain_path), work=str(retain_work), case=None,
                                         scope=None, glossary=None, output=None, max_chars=3500,
                                         budget=64, deadline=900, throughput_threshold=30.0,
                                         translate_references=False)
        with contextlib.redirect_stdout(io.StringIO()):
            lt.cmd_prepare(retain_args)
        retain_source = lt.read_json(retain_work / "source.json")
        retain_plan = lt.read_json(retain_work / "batch_plan.json")
        reference_rows = [r for r in retain_source["sentences"] if r["role"] == "reference"]
        batch_ids = {sid for b in retain_plan["batches"] for sid in b["sentence_ids"]}
        retained_result = lt.read_json(retain_work / "output" / "result.json")
        retained_row = next(r for r in retained_result["translations"] if r["sentence_id"] == reference_rows[0]["id"])
        check(len(reference_rows) == 1 and reference_rows[0]["id"] not in batch_ids
              and retained_row["status"] == "retained_source"
              and retained_row["target_text"] == reference_rows[0]["source_text"],
              "whole references auto-retained outside model batches")
        throughput_args = argparse.Namespace(input=str(retain_path), work=str(Path(directory) / "throughput"),
                                             case=None, scope=None, glossary=None, output=None,
                                             max_chars=3500, budget=64, deadline=1,
                                             throughput_threshold=0.01, translate_references=False)
        with contextlib.redirect_stdout(io.StringIO()):
            lt.cmd_prepare(throughput_args)
        throughput_plan = lt.read_json(Path(directory) / "throughput" / "batch_plan.json")
        check(throughput_plan["throughput_budget_warning"] and throughput_plan["budget_warning"],
              "throughput threshold participates in budget warning")
        fake_pdf = Path(directory) / "scan.pdf"
        fake_pdf.write_bytes(b"%PDF-synthetic-no-text")
        original_extract_pdf = lt.extract_pdf
        lt.extract_pdf = lambda _: {"format": "pdf-bbox-layout", "pages": [], "page_chars": [0],
                                    "low_text_pages": [1], "text_layer_status": "no_text_layer"}
        scan_args = argparse.Namespace(input=str(fake_pdf), work=str(Path(directory) / "scan-work"),
                                       case=None, scope=None, glossary=None, output=None,
                                       max_chars=3500, budget=64, deadline=900,
                                       throughput_threshold=30.0, translate_references=False)
        try:
            lt.cmd_prepare(scan_args)
            scan_message = ""
        except ValueError as exc:
            scan_message = str(exc)
        finally:
            lt.extract_pdf = original_extract_pdf
        check("OCR" in scan_message and "No text was fabricated" in scan_message,
              "no-text PDF gives explicit OCR guidance", scan_message)

    def raw_block(page, index, text, bbox):
        return {"page": page, "block": index, "locator": f"pdf:page[{page}]/block[{index}]",
                "text": text, "bbox": bbox, "page_width": 600.0, "page_height": 800.0}
    front_data = {"pages": [{"page": 1, "blocks": [
        raw_block(1, 1, "Deep Residual Learning for Image Recognition", [50, 30, 400, 50]),
        raw_block(1, 2, "Author Name author@example.org", [50, 55, 400, 70]),
        raw_block(1, 3, "Abstract We propose a residual learning framework.", [50, 90, 500, 120]),
        raw_block(1, 4, "1. Introduction", [50, 140, 300, 160]),
        raw_block(1, 5, "Deep networks have improved recognition.", [50, 180, 500, 210]),
    ]}]}
    front_blocks, _ = lt.pdf_blocks(front_data)
    check([b["role"] for b in front_blocks[:2]] == ["metadata", "metadata"],
          "page-one title and author metadata excluded from body role")
    check(any(b["role"] == "section_title" and b["text"] == "1. Introduction" for b in front_blocks)
          and front_blocks[-1]["section"] == "1. Introduction",
          "numbered PDF heading updates section without splitting failure")
    check(lt.classify_block("A. ImageNet Localization", "References") == "section_title"
          and lt.classify_block("Appendix", "References") == "section_title"
          and lt.classify_block("Appendix A. Additional Proofs", "References") == "section_title"
          and lt.classify_block("A L ARGE L ANGUAGE M ODELS", "R EFERENCES") == "section_title"
          and lt.classify_block("F.1 R O BERT A", "References") == "section_title"
          and lt.classify_block("Attention Visualizations", "References") == "section_title"
          and lt.classify_block("Supplementary methods", "References") == "section_title"
          and lt.classify_block("Jacob Devlin, Ming-Wei Chang, Kenton Lee, and Kristina Toutanova.", "References") == "reference",
          "appendix headings exit references without misclassifying author-list continuations")
    uppercase_front = {"pages": [{"page": 1, "blocks": [
        raw_block(1, 1, "LORA: LOW-RANK ADAPTATION", [50, 30, 400, 50]),
        raw_block(1, 2, "Author Name", [50, 55, 400, 70]),
        raw_block(1, 3, "ABSTRACT—We propose a method.", [50, 90, 500, 120]),
    ]}]}
    uppercase_blocks, _ = lt.pdf_blocks(uppercase_front)
    uppercase_records = lt.expand_blocks(uppercase_blocks)
    check([b["role"] for b in uppercase_blocks[:2]] == ["metadata", "metadata"]
          and any(r["role"] == "section_title" and r["source_text"] == "Abstract" for r in uppercase_records),
          "uppercase Abstract with emdash anchors metadata and heading split")
    check(lt.classify_block("Contact alice@example.org for details. The method reduces error by 50%.") == "body",
          "ordinary body email is not auto-retained metadata")
    appendix_data = {"pages": [{"page": 1, "blocks": [
        raw_block(1, 1, "References", [50, 30, 400, 50]),
        raw_block(1, 2, "Smith, A. (2020). A paper.", [50, 60, 500, 80]),
        raw_block(1, 3, "Supplementary methods", [50, 100, 400, 120]),
        raw_block(1, 4, "This appendix paragraph must enter translation batches.", [50, 130, 500, 160]),
    ]}]}
    appendix_blocks, _ = lt.pdf_blocks(appendix_data)
    check(appendix_blocks[-1]["role"] == "body"
          and appendix_blocks[-1]["content_region"] == "post_reference"
          and appendix_blocks[1]["content_region"] == "bibliography"
          and appendix_blocks[-2]["role"] == "section_title",
          "sentence-case appendix heading separates bibliography and post-reference regions")
    with tempfile.TemporaryDirectory(prefix="paper2cn-appendix-text-") as appendix_dir:
        appendix_path = Path(appendix_dir) / "appendix.txt"
        appendix_path.write_text("References\n\nSmith, A. (2020). A paper.\n\nSupplementary methods\n\nWe describe the additional control experiment and its limitations.", encoding="utf-8")
        plain_appendix = lt.plain_blocks(appendix_path)
    check(plain_appendix[-1]["role"] == "body"
          and plain_appendix[-1]["content_region"] == "post_reference",
          "plain-text post-reference prose cannot silently inherit bibliography retention")

    pages = []
    for page in (1, 2, 3):
        blocks = [raw_block(page, 1, "Repeated Header", [50, 20, 200, 35]),
                  raw_block(page, 2, "Identical body text appears in the middle of the page. " * 2, [50, 300, 500, 350])]
        if page == 1:
            blocks += [raw_block(page, 3, "Yes", [50, 500, 80, 515]),
                       raw_block(page, 4, "Yes", [300, 500, 330, 515])]
        pages.append({"page": page, "blocks": blocks})
    dedup_blocks, exclusions = lt.pdf_blocks({"pages": pages})
    body_texts = [b["text"] for b in dedup_blocks]
    check(sum(t.startswith("Repeated Header") for t in body_texts) == 0
          and len(exclusions) == 3, "positional running headers excluded")
    check(sum(t.startswith("Identical body text") for t in body_texts) == 3,
          "identical mid-page body paragraphs retained")
    check(body_texts.count("Yes") == 2, "nonoverlapping identical table cells retained")

    joined = pl.join_visual_lines(["prompt <b>en-", "gineering with LLaMA</b>"])
    check(joined == "prompt <b>engineering with LLaMA</b>",
          "wrap hyphen repaired through inline tags")
    paired = pl.join_visual_lines(["<b>line one.</b>", "<b>line two.</b>"])
    check(paired == "<b>line one. line two.</b>",
          "adjacent same-style runs merged across a line break")
    balanced = lt.sentence_spans("<b>One bold span. It covers two sentences.</b> Next.")
    check(balanced == ["<b>One bold span.</b>", "<b>It covers two sentences.</b>", "Next."],
          "sentence slicing rebalances a straddling inline span", repr(balanced))

    report = {"skill_version": lt.VERSION, "tests_run": TESTS, "failures": FAILURES,
              "passed": not FAILURES, "note": "Synthetic adversarial regression only; not a translation accuracy score."}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not FAILURES else 1


if __name__ == "__main__":
    raise SystemExit(main())
