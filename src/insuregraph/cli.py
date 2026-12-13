"""``insuregraph`` command-line interface (orchestration only — no business rules here).

Commands:
    insuregraph profile        Write the data-quality report (reports/*.md, *.json).
    insuregraph validate       Run the quality gate; exit 1 if the source data must not be loaded.
    insuregraph config show    Show effective settings and where each came from (secrets masked).
    insuregraph ontology inventory   Write reports/ontology_inventory.md from the OWL file.
    insuregraph ontology mapping     Check the source-to-ontology mapping; show coverage.
    insuregraph ontology release     Rebuild ontology/*.ttl and *.owl from base + additions.
    insuregraph corpus validate  Check the synthetic document corpus (catalog, sources, gold).
    insuregraph corpus render    Validate, then render HTML/DOCX/PDF without ground truth.
    insuregraph corpus parse     Parse the rendered files and score them against the source.
    insuregraph corpus chunks    Build clause chunks (offline) and report their statistics.
    insuregraph eval retrieval   Score vector retrieval on the golden set (no LLM).
    insuregraph eval answers     Baseline RAG answers and answer metrics (local LLM).
    insuregraph extract          Extract concept and product links from clauses (M11).
    insuregraph resolve          Resolve extracted links to IRIs, with a review list (M11).
    insuregraph rdf build      Gate the source data, then build the RDF data graph and report.
    insuregraph neo4j check    Read-only: connect, identify the server, describe the database.
    insuregraph neo4j load     Gate + SHACL, then constraints and an idempotent batched load.
    insuregraph neo4j verify   Read-only: reconcile the loaded graph with the dataset.
    insuregraph neo4j golden   Read-only: run the query pack and compare with expected answers.
    insuregraph neo4j load-docs    Load parsed documents (Document/Version/Section/Clause).
    insuregraph neo4j verify-docs  Read-only: reconcile the document graph.
    insuregraph neo4j link-policies  GOVERNED_BY: policy to wording in force at issue (M12b).
    insuregraph neo4j link-concepts  Concepts and accepted clause links (M12c).
    insuregraph rdf links          The M12 links as RDF, validated with SHACL (M12d).
    insuregraph rag context "…"    Entities and graph facts with paths for a question (M13a).
    insuregraph eval compare       Baseline vs hybrid per category, regressions (M14a).
    insuregraph neo4j embed        Load chunks, embed them locally (Ollama), build the vector index.
    insuregraph neo4j verify-embeddings  Read-only: chunk/embedding/index checks.
    insuregraph neo4j search TEXT  Read-only: nearest chunks to a query (smoke test).
    insuregraph rdf validate   Validate an RDF data graph against the SHACL shapes
                               (--report-dir DIR also writes Markdown + JSON reports).

Exit codes:
    0  success / data passed
    1  data failed validation
    2  usage or configuration error (argparse also uses 2)
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from rdflib import OWL, Graph, URIRef

from insuregraph import profiling
from insuregraph.config import ConfigError, Settings, load_settings
from insuregraph.corpus.questions import PolicyFacts, validate_questions
from insuregraph.corpus.render import DEFAULT_OUT as DEFAULT_RENDER_OUT
from insuregraph.corpus.render import FORMATS, RenderError, render_corpus
from insuregraph.corpus.source import PandocError
from insuregraph.corpus.validate import DEFAULT_CORPUS, validate_corpus
from insuregraph.documents.pipeline import StaleRenderError, parse_corpus
from insuregraph.documents.pipeline import render_report as render_parse_report
from insuregraph.documents.readers import FORMATS as PARSE_FORMATS
from insuregraph.documents.readers import ParseError
from insuregraph.graph.loader import (
    DEFAULT_BATCH_SIZE,
    LoadError,
    LoadRefused,
    guard_target,
    load_dataset,
)
from insuregraph.graph.model import expected_counts
from insuregraph.graph.neo4j_check import Neo4jCheckError, check_database, open_driver
from insuregraph.graph.verify import VerificationReport, verify_graph
from insuregraph.ingestion.gate import run_quality_gate
from insuregraph.log import configure_logging
from insuregraph.ontology.inventory import (
    DEFAULT_ONTOLOGY,
    build_inventory,
    load_ontology,
    render_markdown,
)
from insuregraph.ontology.mapping import DEFAULT_MAPPING, coverage, load_mapping, validate_mapping
from insuregraph.ontology.release import (
    ARCHIVE,
    CHANGES,
    build_release,
    canonical_rdfxml,
    canonical_turtle,
    write_release,
)
from insuregraph.queries.pack import DEFAULT_PACK_DIR, load_pack, run_pack
from insuregraph.queries.report import render_report as render_query_report
from insuregraph.rag.access import Principal
from insuregraph.rdf.builder import BuildInfo, RdfBuildError, build_graph
from insuregraph.rdf.report import render_report, serialize
from insuregraph.validation.shacl import DEFAULT_SHAPES, load_shapes, validate_graph
from insuregraph.validation.shacl_report import Inputs, report_to_dict, sha256_file, write_reports

EXIT_OK, EXIT_DATA_INVALID, EXIT_USAGE = 0, 1, 2
EXIT_UNAVAILABLE = 3  # a service the command needs (Neo4j, Ollama) is down or refused us (M14c)


def service_error(exc: BaseException) -> str | None:
    """A one-line, actionable message when ``exc`` means Neo4j or Ollama is unavailable, else
    None. Used by ``main`` so no command shows a traceback for a stopped service (M14c)."""
    from neo4j.exceptions import AuthError, ServiceUnavailable, SessionExpired

    from insuregraph.rag.embeddings import EmbeddingError
    from insuregraph.rag.generate import GenerationError

    if isinstance(exc, AuthError):
        return "Neo4j refused the login: check NEO4J_USERNAME / NEO4J_PASSWORD in .env"
    if isinstance(exc, (ServiceUnavailable, SessionExpired)):
        return ("Neo4j is not reachable at NEO4J_URI: is the database started in Neo4j Desktop, "
                "and is the Bolt port right? (check with `insuregraph neo4j check`)")  # fmt: skip
    if isinstance(exc, (EmbeddingError, GenerationError)):
        return f"Ollama: {exc}"
    return None


MAX_LISTED = 10

logger = logging.getLogger("insuregraph.cli")


def _version() -> str:
    try:
        return version("insuregraph")
    except PackageNotFoundError:  # running from a source tree without installation
        return "unknown"


# --------------------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------------------


def cmd_profile(args: argparse.Namespace, settings: Settings) -> int:
    return profiling.run(args, default_data_dir=settings.data_dir)


def cmd_validate(args: argparse.Namespace, settings: Settings) -> int:
    data_dir = args.data_dir or settings.data_dir
    result = run_quality_gate(data_dir, args.as_of)

    print(f"Quality gate for {data_dir / 'raw'} (as of {result.as_of.isoformat()})")
    if result.dataset is not None:
        counts = ", ".join(f"{k}={v}" for k, v in result.dataset.counts().items())
        print(f"  Contract:      PASS  ({counts})")
    else:
        print(f"  Contract:      FAIL  ({len(result.contract_errors)} violation(s))")
        for err in result.contract_errors[:MAX_LISTED]:
            print(f"    {err}")
        if len(result.contract_errors) > MAX_LISTED:
            print(f"    ... {len(result.contract_errors) - MAX_LISTED} more")

    status = "PASS" if not result.errors else "FAIL"
    print(
        f"  Dataset rules: {status}  "
        f"({len(result.errors)} error(s), {len(result.warnings)} warning(s))"
    )
    for f in result.errors[:MAX_LISTED]:
        print(f"    {f.severity} {f.check} {f.table} {f.record_id} {f.column}: {f.message}")
    if len(result.errors) > MAX_LISTED:
        print(f"    ... {len(result.errors) - MAX_LISTED} more (run `insuregraph profile`)")

    print(f"Result: {'PASS' if result.passed else 'FAIL'}")
    return EXIT_OK if result.passed else EXIT_DATA_INVALID


def cmd_config_show(args: argparse.Namespace, settings: Settings) -> int:
    neo = settings.neo4j
    rows = [
        ("NEO4J_URI", neo.uri),
        ("NEO4J_USERNAME", neo.username),
        ("NEO4J_PASSWORD", "****" if neo.password else None),
        ("NEO4J_DATABASE", neo.database),
        ("INSUREGRAPH_DATA_DIR", str(settings.data_dir)),
        ("INSUREGRAPH_LOG_LEVEL", settings.log_level),
        ("EMBEDDING_MODEL", settings.embedding_model),
        ("OLLAMA_URL", settings.ollama_url),
        ("LLM_MODEL", settings.llm_model),
        ("RAG_K", settings.rag_k),
        ("RAG_THRESHOLD", settings.rag_threshold),
        ("RAG_FETCH", settings.rag_fetch),
    ]
    print(f"env file: {settings.env_file or 'none found'}")
    for name, value in rows:
        source = settings.sources.get(name, "not set")
        print(f"  {name:<22} {value if value is not None else '<not set>':<28} ({source})")
    try:
        neo.require()
        print("Neo4j settings: complete (connection not tested)")
    except ConfigError as exc:
        print(f"Neo4j settings: incomplete — {exc}")
    return EXIT_OK


def cmd_ontology_inventory(args: argparse.Namespace, settings: Settings) -> int:
    inv = build_inventory(load_ontology(args.ontology))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_markdown(inv), encoding="utf-8")
    n_obj = sum(p.kind == "object" for p in inv.properties)
    print(
        f"Ontology {inv.ontology_iri}: {len(inv.classes)} classes, {n_obj} object properties, "
        f"{len(inv.properties) - n_obj} datatype properties, {inv.triple_count} triples"
    )
    print(f"Wrote {args.out}")
    return EXIT_OK


def cmd_ontology_mapping(args: argparse.Namespace, settings: Settings) -> int:
    inv = build_inventory(load_ontology(args.ontology))
    rows = load_mapping(args.mapping)
    problems = validate_mapping(rows, inv)
    print(f"Mapping {args.mapping} vs ontology {inv.ontology_iri}")
    print(f"  {'table':<14} {'mapped':>6} {'gap':>5} {'excluded':>8}")
    totals = {"mapped": 0, "gap": 0, "excluded": 0}
    for table, counts in coverage(rows).items():
        print(f"  {table:<14} {counts['mapped']:>6} {counts['gap']:>5} {counts['excluded']:>8}")
        for k in totals:
            totals[k] += counts[k]
    print(f"  {'total':<14} {totals['mapped']:>6} {totals['gap']:>5} {totals['excluded']:>8}")
    if problems:
        print(f"Problems ({len(problems)}):")
        for problem in problems:
            print(f"  {problem}")
        return EXIT_DATA_INVALID
    print("Mapping is consistent with the ontology and the data contract.")
    return EXIT_OK


def cmd_ontology_release(args: argparse.Namespace, settings: Settings) -> int:
    g = build_release(args.base, *args.additions)
    ttl, owl = args.out_dir / "insuregraph.owl.ttl", args.out_dir / "insuregraph.owl"
    print(f"Release: {args.base} + {', '.join(map(str, args.additions))} -> {len(g)} triples")
    if args.check:
        stale = [
            path
            for path, text in ((ttl, canonical_turtle(g)), (owl, canonical_rdfxml(g)))
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        for path in stale:
            print(f"  out of date: {path}")
        print("Ontology files are current." if not stale else "Run without --check to rebuild.")
        return EXIT_DATA_INVALID if stale else EXIT_OK
    write_release(g, ttl, owl)
    print(f"Wrote {ttl} and {owl}")
    return EXIT_OK


def cmd_rdf_build(args: argparse.Namespace, settings: Settings) -> int:
    data_dir = args.data_dir or settings.data_dir
    gate = run_quality_gate(data_dir, args.as_of)
    if not gate.passed or gate.dataset is None:
        print(f"Quality gate FAILED for {data_dir / 'raw'}; run `insuregraph validate`. Not built.")
        return EXIT_DATA_INVALID

    tbox = load_ontology(args.ontology)
    inv = build_inventory(tbox)
    info = BuildInfo(
        dataset_version=str(profiling.load_profile(data_dir).get("version", "unknown")),
        ontology_version=str(tbox.value(URIRef(inv.ontology_iri), OWL.versionInfo) or "unknown"),
    )
    try:
        g = build_graph(gate.dataset, load_mapping(args.mapping), inv, info)
    except RdfBuildError as exc:
        print(f"RDF build failed: {exc}")
        return EXIT_DATA_INVALID

    turtle = serialize(g)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(turtle, encoding="utf-8")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        render_report(g, turtle, info.dataset_version, info.ontology_version), encoding="utf-8"
    )
    print(
        f"Built {len(g)} triples (dataset {info.dataset_version}, ontology {info.ontology_version})"
    )
    print(f"Wrote {args.out} and {args.report}")
    return EXIT_OK


def cmd_rdf_validate(args: argparse.Namespace, settings: Settings) -> int:
    if not args.data.is_file():
        raise FileNotFoundError(f"No data graph at {args.data}; run `insuregraph rdf build` first")
    data = Graph().parse(args.data, format="turtle")
    report = validate_graph(data, load_shapes(args.shapes))
    print(f"SHACL {args.shapes} on {args.data} ({len(data)} triples)")
    print(f"  Violations: {len(report.violations)}  Warnings: {len(report.warnings)}")
    # Listed per severity, so a long run of Violations never hides the Warnings.
    for group in (report.violations, report.warnings):
        for r in group[:MAX_LISTED]:
            value = f" value={r.value!r}" if r.value else ""
            print(f"    {r.severity:<9} {r.focus_node} {r.path} {r.component}{value}")
        if len(group) > MAX_LISTED:
            print(f"    ... {len(group) - MAX_LISTED} more {group[0].severity}(s)")
    print(f"Conforms: {'yes' if report.conforms else 'no'}")
    if args.report_dir is not None:
        inputs = Inputs(
            data_path=args.data.as_posix(),
            data_triples=len(data),
            data_sha256=sha256_file(args.data),
            shapes_path=args.shapes.as_posix(),
            shapes_sha256=sha256_file(args.shapes),
        )
        md, js = write_reports(report_to_dict(report, inputs), args.report_dir)
        print(f"Wrote {md} and {js}")
    return EXIT_OK if report.conforms else EXIT_DATA_INVALID


DEFAULT_LINK_SHAPES = Path("shacl/insuregraph-link-shapes.ttl")


def cmd_rdf_links(args: argparse.Namespace, settings: Settings) -> int:
    """GOVERNED_BY and clause links as RDF; SHACL on data ∪ links ∪ ontology (M12d)."""
    from insuregraph.rdf.links import build_links_graph, validate_links

    data_dir = args.data_dir or settings.data_dir
    gate = run_quality_gate(data_dir)
    if not gate.passed or gate.dataset is None:
        print(f"Quality gate FAILED for {data_dir / 'raw'}; run `insuregraph validate`.")
        return EXIT_DATA_INVALID
    governing = _governing(args, settings)
    concepts = _concept_rows(args, settings)
    if governing is None or concepts is None:
        return EXIT_DATA_INVALID
    gov_rows, _ = governing
    concept_rows, _, _ = concepts
    tbox = load_ontology(args.ontology)
    inv = build_inventory(tbox)
    info = BuildInfo(
        dataset_version=str(profiling.load_profile(data_dir).get("version", "unknown")),
        ontology_version=str(tbox.value(URIRef(inv.ontology_iri), OWL.versionInfo) or "unknown"),
    )
    data = build_graph(gate.dataset, load_mapping(args.mapping), inv, info)
    report_entries = _corpus_report(args, settings).entries
    links = build_links_graph(report_entries, gov_rows, concept_rows)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(serialize(links), encoding="utf-8")
    report = validate_links(data, links, tbox, load_shapes(args.shapes))
    print(f"Links graph: {len(links)} triples ({len(gov_rows)} governedBy, "
          f"{sum(len(v) for v in concept_rows.links.values())} clause → concept, "
          f"{len(concept_rows.products)} clause → product); wrote {args.out}")  # fmt: skip
    print(f"SHACL {args.shapes} on data ∪ links ∪ ontology")
    print(f"  Violations: {len(report.violations)}  Warnings: {len(report.warnings)}")
    for r in report.violations[:MAX_LISTED]:
        print(f"    {r.severity:<9} {r.focus_node} {r.path} {r.component} {r.message}")
    print(f"Conforms: {'yes' if report.conforms else 'no'}")
    if args.report_dir is not None:
        inputs = Inputs(
            data_path=args.out.as_posix(), data_triples=len(links),
            data_sha256=sha256_file(args.out), shapes_path=args.shapes.as_posix(),
            shapes_sha256=sha256_file(args.shapes),
            generated_by="Generated by `insuregraph rdf links --report-dir …`; the shapes ran on "
                         "this links graph together with the data graph and the ontology.",
        )  # fmt: skip
        md, js = write_reports(report_to_dict(report, inputs), args.report_dir,
                               stem="link_validation")  # fmt: skip
        print(f"Wrote {md} and {js}")
    return EXIT_OK if report.conforms else EXIT_DATA_INVALID


def cmd_neo4j_check(args: argparse.Namespace, settings: Settings) -> int:
    neo = settings.neo4j.require()  # ConfigError -> exit 2 with an actionable message
    assert neo.database is not None
    driver = open_driver(neo)
    try:
        inv = check_database(driver, neo.database)
    except Neo4jCheckError as exc:
        print(f"Neo4j check FAILED: {exc}")
        return EXIT_DATA_INVALID
    finally:
        driver.close()
    print(f"Connected to {inv.server_address} ({inv.server_agent}, {inv.edition} {inv.version})")
    print(f"Database {inv.database!r}: status {inv.database_status}, {inv.total_nodes} nodes")
    for title, counts in (("Labels", inv.labels), ("Relationships", inv.relationship_types)):
        print(f"  {title}: " + (", ".join(f"{k}={v}" for k, v in counts.items()) or "none"))
    print("  Constraints: " + ("; ".join(inv.constraints) or "none"))
    if inv.is_empty:
        print("The database is empty.")
    else:
        print("The database is NOT empty. Nothing was changed; decide how to proceed before M5b.")
    return EXIT_OK


def _validated_dataset(args: argparse.Namespace, settings: Settings, with_shacl: bool):
    """Quality gate (and, for loading, RDF build + SHACL). Returns the Dataset or None."""
    data_dir = args.data_dir or settings.data_dir
    gate = run_quality_gate(data_dir)
    if not gate.passed or gate.dataset is None:
        print(f"Quality gate FAILED for {data_dir / 'raw'}; run `insuregraph validate`.")
        return None
    print(f"Quality gate: PASS ({len(gate.warnings)} warning(s))")
    if not with_shacl:
        return gate.dataset
    tbox = load_ontology(DEFAULT_ONTOLOGY)
    inv = build_inventory(tbox)
    version = str(profiling.load_profile(data_dir).get("version", "unknown"))
    ontology_version = str(tbox.value(URIRef(inv.ontology_iri), OWL.versionInfo) or "unknown")
    try:
        g = build_graph(
            gate.dataset, load_mapping(DEFAULT_MAPPING), inv, BuildInfo(version, ontology_version)
        )
    except RdfBuildError as exc:
        print(f"RDF build failed: {exc}")
        return None
    shacl = validate_graph(g, load_shapes(DEFAULT_SHAPES))
    if not shacl.conforms:
        print(f"SHACL: {len(shacl.violations)} violation(s); run `insuregraph rdf validate`.")
        return None
    print(f"SHACL: conforms ({len(shacl.warnings)} warning(s))")
    return gate.dataset


def _print_verification(report: VerificationReport) -> None:
    print(f"Verification of {report.database!r}: {'PASS' if report.passed else 'FAIL'}")
    for c in report.checks:
        if c.name.startswith(("nodes:", "relationships:", "total_nodes")):
            print(f"  {'ok ' if c.ok else 'BAD'} {c.name:<28} expected {c.expected:>5}  "
                  f"actual {c.actual:>5}")  # fmt: skip
    other = [c for c in report.checks if not c.name.startswith(("nodes:", "relationships:",
                                                                "total_nodes"))]  # fmt: skip
    print(f"  {sum(c.ok for c in other)}/{len(other)} integrity checks passed "
          "(keys, cardinality, unlinked customers, allocations, sample traversal)")  # fmt: skip
    for c in report.failures:
        print(f"  FAILED {c.name}: expected {c.expected!r}, actual {c.actual!r}")


def cmd_neo4j_load(args: argparse.Namespace, settings: Settings) -> int:
    neo = settings.neo4j.require()
    assert neo.database is not None
    dataset = _validated_dataset(args, settings, with_shacl=True)
    if dataset is None:
        print("Nothing was written.")
        return EXIT_DATA_INVALID
    nodes, rels = expected_counts(dataset)
    print(f"Plan: {sum(nodes.values())} nodes {nodes}")
    print(f"      {sum(rels.values())} relationships {rels}")
    driver = open_driver(neo)
    try:
        inv = check_database(driver, neo.database)
        guard_target(inv)
        print(f"Target {inv.database!r}: {inv.database_status}, {inv.total_nodes} nodes before")
        if args.dry_run:
            print("Dry run: nothing was written.")
            return EXIT_OK
        stats = load_dataset(driver, neo.database, dataset, batch_size=args.batch_size)
        print(
            f"Load: {stats.batches} batches; created {stats.nodes_created} nodes, "
            f"{stats.relationships_created} relationships, {stats.constraints_added} "
            f"constraints; set {stats.properties_set} properties"
        )
        report = verify_graph(driver, neo.database, dataset)
    except (Neo4jCheckError, LoadRefused, LoadError) as exc:
        print(f"Load stopped: {exc}")
        return EXIT_DATA_INVALID
    finally:
        driver.close()
    _print_verification(report)
    return EXIT_OK if report.passed else EXIT_DATA_INVALID


def cmd_neo4j_verify(args: argparse.Namespace, settings: Settings) -> int:
    neo = settings.neo4j.require()
    assert neo.database is not None
    dataset = _validated_dataset(args, settings, with_shacl=False)
    if dataset is None:
        return EXIT_DATA_INVALID
    driver = open_driver(neo)
    try:
        report = verify_graph(driver, neo.database, dataset)
    finally:
        driver.close()
    _print_verification(report)
    return EXIT_OK if report.passed else EXIT_DATA_INVALID


def cmd_neo4j_golden(args: argparse.Namespace, settings: Settings) -> int:
    neo = settings.neo4j.require()
    assert neo.database is not None
    pack = load_pack(args.pack)
    if args.only:
        pack = tuple(q for q in pack if q.id in set(args.only))
        if not pack:
            raise ValueError(f"No queries match {args.only}")
    dataset = _validated_dataset(args, settings, with_shacl=False)
    if dataset is None:
        return EXIT_DATA_INVALID
    driver = open_driver(neo)
    try:
        results = run_pack(driver, neo.database, pack, dataset)
    finally:
        driver.close()
    for r in results:
        print(f"  {'PASS' if r.ok else 'FAIL'} {r.query_id:<7} {json.dumps(r.params):<45} "
              f"{len(r.actual):>4} row(s)")  # fmt: skip
        if not r.ok:
            print(f"       expected {len(r.expected)} row(s), first: {r.expected[:1]}")
            print(f"       actual   {len(r.actual)} row(s), first: {r.actual[:1]}")
    failed = [r for r in results if not r.ok]
    print(
        f"Query pack on {neo.database!r}: {len(results) - len(failed)}/{len(results)} cases match"
    )
    if failed:
        return EXIT_DATA_INVALID
    if args.report is not None:
        if args.only:
            raise ValueError("--report needs the full pack (do not combine with --only)")
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(render_query_report(pack, dataset), encoding="utf-8")
        print(f"Wrote {args.report}")
    return EXIT_OK


def _corpus_report(args: argparse.Namespace, settings: Settings):
    from insuregraph.domain.models import Policy, Product
    from insuregraph.ingestion.readers import read_records

    raw = (args.data_dir or settings.data_dir) / "raw"
    policies = read_records(raw / "policies.csv", Policy)
    products = {p.product_id for p in read_records(raw / "products.csv", Product)}
    kinds = build_inventory(load_ontology(args.ontology)).term_kinds()
    report = validate_corpus(
        args.corpus, products, [(p.product_id, p.issue_date) for p in policies], kinds
    )
    index = {p.policy_id: PolicyFacts(p.product_id, p.issue_date) for p in policies}
    n_q, n_cases, problems = validate_questions(args.corpus, report, index)
    report.problems.extend(problems)
    report.question_counts = (n_q, n_cases)
    return report


def cmd_corpus_render(args: argparse.Namespace, settings: Settings) -> int:
    try:
        report = _corpus_report(args, settings)
        if not report.ok:
            print(f"Corpus has {len(report.problems)} problem(s); run `insuregraph corpus "
                  "validate`. Nothing rendered.")  # fmt: skip
            return EXIT_DATA_INVALID
        manifest = render_corpus(args.corpus, report.entries, args.out, tuple(args.formats))
    except (PandocError, RenderError) as exc:
        print(f"Render failed: {exc}")
        return EXIT_USAGE
    for d in manifest["documents"]:
        parts = []
        for fmt, o in d["outputs"].items():
            extra = f", {o['pages']} p" if "pages" in o else ""
            parts.append(f"{fmt} {o['bytes'] // 1024} KB{extra}")
        print(f"  {d['doc_id']:<12} v{d['version']}  " + " · ".join(parts))
    tools = ", ".join(manifest["tools"].values())
    print(f"Rendered {len(manifest['documents'])} document version(s) with {tools}")
    print(f"Wrote {args.out / 'manifest.json'}")
    return EXIT_OK


def cmd_corpus_parse(args: argparse.Namespace, settings: Settings) -> int:
    from importlib.metadata import version as package_version

    try:
        report = _corpus_report(args, settings)
        if not report.ok:
            print("Corpus is invalid; run `insuregraph corpus validate`.")
            return EXIT_DATA_INVALID
        parsed, scores, manifest = parse_corpus(
            args.corpus, report, args.rendered, tuple(args.formats)
        )
    except (PandocError, ParseError, StaleRenderError) as exc:
        print(f"Parse failed: {exc}")
        return EXIT_USAGE
    text = render_parse_report(scores, manifest, package_version("pdfplumber"))
    summary = [line for line in text.splitlines() if line.startswith("| ")][:11]
    print("\n".join(summary))
    print(f"Parsed {len(parsed)} file(s); normalised JSON in {args.rendered / 'parsed'}")
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(text, encoding="utf-8")
        print(f"Wrote {args.report}")
    imperfect = [s for s in scores if not s.perfect]
    return EXIT_OK if not imperfect else EXIT_DATA_INVALID


def cmd_corpus_validate(args: argparse.Namespace, settings: Settings) -> int:
    try:
        report = _corpus_report(args, settings)
    except PandocError as exc:
        print(f"Corpus check could not run: {exc}")
        return EXIT_USAGE
    clauses = sum(len(d.clauses) for d in report.documents.values())
    gold = f"gold {report.gold_concepts} concept + {report.gold_products} product links"
    print(
        f"Corpus {args.corpus}: {len(report.entries)} document version(s), "
        f"{clauses} clauses, {gold}"
    )
    for e in report.entries:
        end = e.effective_to.isoformat() if e.effective_to else "open"
        print(f"  {e.doc_id:<12} v{e.version} {e.doc_type:<22} {e.effective_from} → {end:<10} "
              f"{'|'.join(e.products)}")  # fmt: skip
    for product, counts in report.coverage.items():
        print(f"  coverage {product}: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    n_q, n_cases = report.question_counts
    print(f"  document golden questions: {n_q} questions, {n_cases} cases")
    if report.problems:
        print(f"Problems ({len(report.problems)}):")
        for p in report.problems[: MAX_LISTED * 3]:
            print(f"  {p}")
        return EXIT_DATA_INVALID
    print("Corpus is consistent.")
    return EXIT_OK


def _parsed_corpus(args: argparse.Namespace, settings: Settings):
    """Validate, parse every rendition, cross-check formats. (report, parses, manifest) or None."""
    from insuregraph.graph.documents import check_agreement

    report = _corpus_report(args, settings)
    if not report.ok:
        print("Corpus is invalid; run `insuregraph corpus validate`. Nothing was written.")
        return None
    parsed, _, manifest = parse_corpus(args.corpus, report, args.rendered)
    parses: dict = {}
    for doc in parsed:
        parses.setdefault((doc.doc_id, doc.version), {})[doc.format] = doc
    problems = [p for group in parses.values() for p in check_agreement(group)]
    if problems:
        print("Formats disagree or parsers warned; nothing was written:")
        for problem in problems[:MAX_LISTED]:
            print(f"  {problem}")
        return None
    return report, parses, manifest


def _document_rows(args: argparse.Namespace, settings: Settings):
    """Validate, parse every rendition, cross-check formats, build rows. None on failure."""
    from insuregraph.graph.documents import build_rows

    prepared = _parsed_corpus(args, settings)
    if prepared is None:
        return None
    report, parses, manifest = prepared
    by_key = {(d["doc_id"], d["version"]): d for d in manifest["documents"]}
    renditions = {k: d["outputs"] for k, d in by_key.items()}
    source_sha = {k: d["source_sha256"] for k, d in by_key.items()}
    rows = build_rows(report.entries, parses, renditions, source_sha)
    return rows, _wording_cases(args.corpus, report.entries)


def _wording_cases(corpus: Path, entries) -> list[tuple[str, str]]:
    """(policy, wording version key) pairs from the golden questions' evidence (M7d)."""
    from insuregraph.corpus.questions import load_questions
    from insuregraph.graph.documents import version_key

    by_key = {(e.doc_id, e.version): e for e in entries}
    cases = []
    for q in load_questions(corpus)["questions"]:
        for case in q["cases"]:
            for ev in case.get("evidence", []):
                entry = by_key.get((ev["doc_id"], ev["version"]))
                if case.get("policy_id") and entry and entry.doc_type == "policy_wording":
                    cases.append((case["policy_id"], version_key(ev["doc_id"], ev["version"])))
    return sorted(set(cases))


def _governing(args: argparse.Namespace, settings: Settings):
    """Validated catalog + policies → (GOVERNED_BY rows, gold cases). None on failure."""
    from insuregraph.domain.models import Policy
    from insuregraph.graph.policy_links import GovernanceError, PolicyFacts, governing_rows
    from insuregraph.ingestion.readers import read_records

    report = _corpus_report(args, settings)
    if not report.ok:
        print(f"Corpus has {len(report.problems)} problem(s); run `insuregraph corpus validate`.")
        return None
    raw = (args.data_dir or settings.data_dir) / "raw"
    policies = [PolicyFacts(p.policy_id, p.product_id, p.issue_date)
                for p in read_records(raw / "policies.csv", Policy)]  # fmt: skip
    try:
        rows = governing_rows(report.entries, policies)
    except GovernanceError as exc:
        print(f"Link stopped: {exc}")
        return None
    return rows, _wording_cases(args.corpus, report.entries)


def _print_link_checks(checks, database: str) -> bool:
    passed = all(c.ok for c in checks)
    print(f"Policy link verification of {database!r}: {'PASS' if passed else 'FAIL'}")
    for c in checks:
        print(f"  {'ok ' if c.ok else 'BAD'} {c.name:<34} expected {c.expected!s:<18} "
              f"actual {c.actual!s}")  # fmt: skip
    return passed


def cmd_neo4j_link_policies(args: argparse.Namespace, settings: Settings) -> int:
    """GOVERNED_BY from each policy to the wording in force at its issue date (M12b)."""
    from insuregraph.graph.policy_links import link_policies, rows_by_version, verify_policy_links

    neo = settings.neo4j.require()
    assert neo.database is not None
    prepared = _governing(args, settings)
    if prepared is None:
        return EXIT_DATA_INVALID
    rows, cases = prepared
    print(f"Plan: {len(rows)} GOVERNED_BY edges (one per policy), derived from the catalog")
    for key, n in rows_by_version(rows).items():
        print(f"      {key:<16} {n:>4} policies")
    driver = open_driver(neo)
    try:
        inv = check_database(driver, neo.database)
        guard_target(inv)
        if args.dry_run:
            print("Dry run: nothing was written.")
            return EXIT_OK
        stats = link_policies(driver, neo.database, rows)
        print(f"Link: created {stats.created}, removed {stats.removed} stale GOVERNED_BY edges")
        checks = verify_policy_links(driver, neo.database, rows, cases)
    except (Neo4jCheckError, LoadRefused, LoadError) as exc:
        print(f"Link stopped: {exc}")
        return EXIT_DATA_INVALID
    finally:
        driver.close()
    return EXIT_OK if _print_link_checks(checks, neo.database) else EXIT_DATA_INVALID


def _concept_rows(args: argparse.Namespace, settings: Settings):
    """Resolve the saved extractions → (ConceptRows, governing (policy, version) for gold)."""
    import hashlib

    from insuregraph.domain.models import Product
    from insuregraph.graph.concept_links import build_concept_rows, run_id_for
    from insuregraph.ingestion.readers import read_records

    loaded = _saved_extractions(args.extraction)
    if loaded is None:
        return None
    governing = _governing(args, settings)
    if governing is None:
        return None
    gov_rows, cases = governing
    raw = (args.data_dir or settings.data_dir) / "raw"
    products = {p.product_id for p in read_records(raw / "products.csv", Product)}
    inv = build_inventory(load_ontology(args.ontology))
    resolution = _resolve_saved(loaded, inv, products)
    inputs = {m: data for m, (_, data) in loaded.items()}
    try:
        rows = build_concept_rows(
            resolution, inv, run_id=run_id_for(inputs), methods=tuple(sorted(loaded)),
            extraction_sha256={m: hashlib.sha256(d).hexdigest() for m, d in inputs.items()},
        )  # fmt: skip
    except LoadRefused as exc:
        print(f"Link stopped: {exc}")
        return None
    governs = {r["start"]: r["end"] for r in gov_rows}
    return rows, [(pid, governs[pid]) for pid, _ in cases], len(resolution.review)


def _print_concept_checks(checks, database: str) -> bool:
    passed = all(c.ok for c in checks)
    print(f"Concept link verification of {database!r}: {'PASS' if passed else 'FAIL'}")
    for c in checks:
        print(f"  {'ok ' if c.ok else 'BAD'} {c.name:<28} expected {c.expected!s:<8} "
              f"actual {c.actual!s}")  # fmt: skip
    return passed


def cmd_neo4j_link_concepts(args: argparse.Namespace, settings: Settings) -> int:
    """Concepts from the ontology, accepted clause links with provenance (M12c)."""
    from insuregraph.graph.concept_links import link_concepts, verify_concept_links

    neo = settings.neo4j.require()
    assert neo.database is not None
    prepared = _concept_rows(args, settings)
    if prepared is None:
        return EXIT_DATA_INVALID
    rows, governing, n_review = prepared
    links = {rel: len(items) for rel, items in rows.links.items()}
    print(f"Plan: {len(rows.concepts)} concepts, {len(rows.subclass_of)} SUBCLASS_OF; "
          f"run {rows.run['run_id']} ({' + '.join(rows.run['methods'])})")  # fmt: skip
    print(f"      accepted links {links}, clause APPLIES_TO {len(rows.products)}; "
          f"{n_review} review items stay out of the graph")  # fmt: skip
    driver = open_driver(neo)
    try:
        inv = check_database(driver, neo.database)
        guard_target(inv)
        if args.dry_run:
            print("Dry run: nothing was written.")
            return EXIT_OK
        stats = link_concepts(driver, neo.database, rows)
        print(f"Link: created {stats.nodes_created} nodes, {stats.relationships_created} "
              f"relationships; removed {stats.relationships_deleted} from other runs")  # fmt: skip
        checks = verify_concept_links(driver, neo.database, rows, governing)
    except (Neo4jCheckError, LoadRefused, LoadError) as exc:
        print(f"Link stopped: {exc}")
        return EXIT_DATA_INVALID
    finally:
        driver.close()
    return EXIT_OK if _print_concept_checks(checks, neo.database) else EXIT_DATA_INVALID


def cmd_neo4j_verify_concept_links(args: argparse.Namespace, settings: Settings) -> int:
    from insuregraph.graph.concept_links import verify_concept_links

    neo = settings.neo4j.require()
    assert neo.database is not None
    prepared = _concept_rows(args, settings)
    if prepared is None:
        return EXIT_DATA_INVALID
    rows, governing, _ = prepared
    driver = open_driver(neo)
    try:
        checks = verify_concept_links(driver, neo.database, rows, governing)
    finally:
        driver.close()
    return EXIT_OK if _print_concept_checks(checks, neo.database) else EXIT_DATA_INVALID


def cmd_neo4j_golden_links(args: argparse.Namespace, settings: Settings) -> int:
    """The link pack (queries/links) against the graph; oracles from the offline rows (M12d)."""
    from insuregraph.domain.models import Policy
    from insuregraph.ingestion.readers import read_records
    from insuregraph.queries.link_oracle import LINK_ORACLES, LinkContext

    neo = settings.neo4j.require()
    assert neo.database is not None
    governing = _governing(args, settings)
    concepts = _concept_rows(args, settings)
    if governing is None or concepts is None:
        return EXIT_DATA_INVALID
    gov_rows, _ = governing
    rows, _, _ = concepts
    raw = (args.data_dir or settings.data_dir) / "raw"
    policies = read_records(raw / "policies.csv", Policy)
    ctx = LinkContext(
        insured={p.policy_id: p.insured_customer_id for p in policies},
        governs={r["start"]: r["end"] for r in gov_rows},
        links=tuple(
            (r["start"], rel, r["end"]) for rel, items in rows.links.items() for r in items
        ),  # fmt: skip
        names={r["key"]: r["props"]["name"] for r in rows.concepts},
        parents={
            c["key"]: tuple(s["end"] for s in rows.subclass_of if s["start"] == c["key"])
            for c in rows.concepts
        },  # fmt: skip
    )
    pack = load_pack(args.pack)
    driver = open_driver(neo)
    try:
        results = run_pack(driver, neo.database, pack, ctx, oracles=LINK_ORACLES)
    finally:
        driver.close()
    for r in results:
        print(f"  {'PASS' if r.ok else 'FAIL'} {r.query_id:<7} {json.dumps(r.params):<28} "
              f"{len(r.actual):>4} row(s)")  # fmt: skip
        if not r.ok:
            print(f"       expected {len(r.expected)} row(s), first: {r.expected[:1]}")
            print(f"       actual   {len(r.actual)} row(s), first: {r.actual[:1]}")
    failed = [r for r in results if not r.ok]
    print(f"Link pack on {neo.database!r}: {len(results) - len(failed)}/{len(results)} cases match")
    return EXIT_DATA_INVALID if failed else EXIT_OK


def cmd_neo4j_verify_policy_links(args: argparse.Namespace, settings: Settings) -> int:
    from insuregraph.graph.policy_links import verify_policy_links

    neo = settings.neo4j.require()
    assert neo.database is not None
    prepared = _governing(args, settings)
    if prepared is None:
        return EXIT_DATA_INVALID
    rows, cases = prepared
    driver = open_driver(neo)
    try:
        checks = verify_policy_links(driver, neo.database, rows, cases)
    finally:
        driver.close()
    return EXIT_OK if _print_link_checks(checks, neo.database) else EXIT_DATA_INVALID


def _print_doc_checks(checks, database: str) -> bool:
    passed = all(c.ok for c in checks)
    print(f"Document graph verification of {database!r}: {'PASS' if passed else 'FAIL'}")
    for c in checks:
        print(f"  {'ok ' if c.ok else 'BAD'} {c.name:<34} expected {c.expected!s:<22} "
              f"actual {c.actual!s}")  # fmt: skip
    return passed


def cmd_neo4j_load_docs(args: argparse.Namespace, settings: Settings) -> int:
    from insuregraph.graph.documents import load_documents, verify_documents

    neo = settings.neo4j.require()
    assert neo.database is not None
    try:
        prepared = _document_rows(args, settings)
    except (PandocError, ParseError, StaleRenderError) as exc:
        print(f"Load stopped: {exc}")
        return EXIT_USAGE
    if prepared is None:
        return EXIT_DATA_INVALID
    rows, cases = prepared
    plan = {label: len(items) for label, items in rows.nodes.items()}
    print(f"Plan: nodes {plan}")
    print(f"      relationships { {t: len(r) for t, r in rows.rels.items()} }")
    driver = open_driver(neo)
    try:
        inv = check_database(driver, neo.database)
        guard_target(inv)
        if args.dry_run:
            print("Dry run: nothing was written.")
            return EXIT_OK
        stats = load_documents(driver, neo.database, rows, existing_labels=set(inv.labels))
        print(f"Load: created {stats.nodes_created} nodes, {stats.relationships_created} "
              f"relationships, {stats.constraints_added} constraints")  # fmt: skip
        checks = verify_documents(driver, neo.database, rows, cases)
    except (Neo4jCheckError, LoadRefused, LoadError) as exc:
        print(f"Load stopped: {exc}")
        return EXIT_DATA_INVALID
    finally:
        driver.close()
    return EXIT_OK if _print_doc_checks(checks, neo.database) else EXIT_DATA_INVALID


def cmd_neo4j_verify_docs(args: argparse.Namespace, settings: Settings) -> int:
    from insuregraph.graph.documents import verify_documents

    neo = settings.neo4j.require()
    assert neo.database is not None
    prepared = _document_rows(args, settings)
    if prepared is None:
        return EXIT_DATA_INVALID
    rows, cases = prepared
    driver = open_driver(neo)
    try:
        checks = verify_documents(driver, neo.database, rows, cases)
    finally:
        driver.close()
    return EXIT_OK if _print_doc_checks(checks, neo.database) else EXIT_DATA_INVALID


def _chunks(args: argparse.Namespace, settings: Settings):
    from insuregraph.rag.chunks import build_chunks

    prepared = _parsed_corpus(args, settings)
    if prepared is None:
        return None
    report, parses, _ = prepared
    return build_chunks(report.entries, parses, args.max_chars)


def _chunk_report(chunks, max_chars: int) -> str:
    from insuregraph.rag.chunks import chunk_statistics

    st = chunk_statistics(chunks)
    lines = [
        "# Chunk Statistics",
        "",
        "Generated by `insuregraph corpus chunks --report reports/chunk_statistics.md`.",
        f"One chunk per clause with a context header; size limit {max_chars} characters.",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Chunks | {st['chunks']} |",
        f"| Clauses covered | {st['clauses']} |",
        f"| Clauses split by the size limit | {st['split_clauses']} |",
        f"| Characters min / median / max | {st['chars']['min']} / {st['chars']['median']} / "
        f"{st['chars']['max']} |",
        f"| Words min / median / max | {st['words']['min']} / {st['words']['median']} / "
        f"{st['words']['max']} |",
        f"| Chunks containing table rows | {st['with_table_rows']} |",
        f"| Chunks spanning pages | {st['spanning_pages']} |",
        "",
        "| Document type | Chunks |",
        "|---|---:|",
        *(f"| {k} | {v} |" for k, v in st["by_doc_type"].items()),
        "",
        "## Example chunk",
        "",
        "```text",
        next(c.text for c in chunks if c.key.endswith("PW-DIS-OWN-4.1#1") and "@2" in c.key),
        "```",
    ]
    return "\n".join(lines) + "\n"


def cmd_corpus_chunks(args: argparse.Namespace, settings: Settings) -> int:
    try:
        chunks = _chunks(args, settings)
    except (PandocError, ParseError, StaleRenderError) as exc:
        print(f"Chunking stopped: {exc}")
        return EXIT_USAGE
    if chunks is None:
        return EXIT_DATA_INVALID
    text = _chunk_report(chunks, args.max_chars)
    print("\n".join(line for line in text.splitlines() if line.startswith("| ")))
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(text, encoding="utf-8")
        print(f"Wrote {args.report}")
    return EXIT_OK


def _embedder(args: argparse.Namespace, settings: Settings):
    from insuregraph.rag.embeddings import OllamaEmbedder

    return OllamaEmbedder(model=args.model or settings.embedding_model, url=settings.ollama_url)


def cmd_neo4j_embed(args: argparse.Namespace, settings: Settings) -> int:
    from insuregraph.graph.chunks import load_chunks_and_embed
    from insuregraph.rag.embeddings import EmbeddingError

    neo = settings.neo4j.require()
    assert neo.database is not None
    try:
        embedder = _embedder(args, settings)
        chunks = _chunks(args, settings)
    except (PandocError, ParseError, StaleRenderError, EmbeddingError) as exc:
        print(f"Embedding stopped: {exc}")
        return EXIT_USAGE
    if chunks is None:
        return EXIT_DATA_INVALID
    print(f"Plan: {len(chunks)} chunks, model {embedder.model!r} via {embedder.url} (local only)")
    driver = open_driver(neo)
    try:
        inv = check_database(driver, neo.database)
        guard_target(inv)
        if args.dry_run:
            print("Dry run: nothing was written or embedded.")
            return EXIT_OK
        stats = load_chunks_and_embed(driver, neo.database, chunks, embedder)
    except (Neo4jCheckError, LoadRefused, LoadError, EmbeddingError) as exc:
        print(f"Embedding stopped: {exc}")
        return EXIT_DATA_INVALID
    finally:
        driver.close()
    print(f"Chunks: created {stats.nodes_created} nodes, {stats.relationships_created} "
          f"FROM_CLAUSE edges")  # fmt: skip
    print(f"Embeddings: {stats.embedded} computed, {stats.skipped} unchanged (skipped); "
          f"{stats.dimensions} dimensions; {stats.seconds:.1f}s; index {stats.index}")  # fmt: skip
    return EXIT_OK


def cmd_neo4j_verify_embeddings(args: argparse.Namespace, settings: Settings) -> int:
    from neo4j import RoutingControl

    from insuregraph.graph.chunks import (
        INDEX_STATE,
        emb_property,
        index_name,
        self_match_cypher,
        verification_queries,
    )  # fmt: skip

    neo = settings.neo4j.require()
    assert neo.database is not None
    chunks = _chunks(args, settings)
    if chunks is None:
        return EXIT_DATA_INVALID
    model = args.model or settings.embedding_model
    expected = {"chunks": len(chunks), "from_clause": len(chunks), "chunks_without_clause": 0,
                "clauses_without_chunk": 0, "embedded": len(chunks), "stale_embeddings": 0,
                "chunks_without_pages": 0}  # fmt: skip
    driver = open_driver(neo)
    ok = True
    try:

        def read(query: str, **params):
            records, _, _ = driver.execute_query(query, parameters_=params,
                                                 database_=neo.database,
                                                 routing_=RoutingControl.READ)  # fmt: skip
            return [dict(r) for r in records]

        for name, query in verification_queries(model).items():
            actual = int(read(query)[0]["n"])
            ok &= actual == expected[name]
            print(f"  {'ok ' if actual == expected[name] else 'BAD'} {name:<24} "
                  f"expected {expected[name]:>4}  actual {actual:>4}")  # fmt: skip
        state = read(INDEX_STATE, name=index_name(model))
        online = bool(state) and state[0]["state"] == "ONLINE"
        ok &= online
        print(f"  {'ok ' if online else 'BAD'} index {index_name(model)}: "
              f"{state[0] if state else 'missing'}")  # fmt: skip
        sample = [c.key for c in chunks[:: max(1, len(chunks) // 5)]][:5]
        for key in sample:
            hit = read(self_match_cypher(model), key=key, prop=emb_property(model))
            good = bool(hit) and hit[0]["key"] == key
            ok &= good
            print(f"  {'ok ' if good else 'BAD'} self-match {key}: {hit[0] if hit else None}")
    finally:
        driver.close()
    print(f"Embedding verification ({model}): {'PASS' if ok else 'FAIL'}")
    return EXIT_OK if ok else EXIT_DATA_INVALID


def _snapshot(args: argparse.Namespace, settings: Settings) -> date | None:
    """The data snapshot date status facts are true on (M14c), from DATASET_PROFILE.json."""
    data_dir = getattr(args, "data_dir", None) or settings.data_dir
    return profiling.snapshot_date(profiling.load_profile(data_dir))


def cmd_rag_ask(args: argparse.Namespace, settings: Settings) -> int:
    """Answer one question as a principal (M14c). Writes one ``rag_request`` log line; a
    stopped Neo4j or Ollama ends with a one-line message and exit code 3 (see ``main``)."""
    from insuregraph.evaluation.goldset import EvalCase
    from insuregraph.rag.generate import OllamaChat
    from insuregraph.rag.systems import BaselineSystem, HybridSystem
    from insuregraph.rag.systems import Settings as SystemSettings

    principal = Principal.parse(args.principal)  # refuse a malformed principal before any I/O
    neo = settings.neo4j.require()
    assert neo.database is not None
    chat = OllamaChat(model=args.llm_model or settings.llm_model, url=settings.ollama_url)
    driver = open_driver(neo)
    try:
        shared = SystemSettings(driver, neo.database, _embedder(args, settings), chat, args.k,
                                args.threshold, args.fetch,
                                as_of=_snapshot(args, settings))  # fmt: skip
        variant = "v1" if args.system == "hybrid" else "v2"
        system = (BaselineSystem(shared) if args.system == "baseline"
                  else HybridSystem(shared, variant=variant))  # fmt: skip
        case = EvalCase(case_id="ask", question_id="ask", question=args.question, kind="ask",
                        expect_abstain=False, principal=str(principal))  # fmt: skip
        out = system.answer(case)
    finally:
        driver.close()
    print(f"Asked as: {principal}   system: {system.name}")
    print(f"Answer: {out.rag.answer}")
    print(f"Citations: {', '.join(out.rag.citations) or '—'}")
    if out.rag.abstained:
        print(f"(abstained: {out.rag.abstained_by})")
    if out.detail is not None:
        cited = set(out.rag.citations)
        for f in out.detail.context.facts:
            if f.fid in cited:
                print(f"  {f.fid}  {f.text}\n       path: {f.path}")
    return EXIT_OK


def cmd_ui(args: argparse.Namespace, settings: Settings) -> int:
    """Local chat page over baseline | hybrid | hybrid-v2, with evidence to verify (after M14).

    Systems are built once (one Neo4j driver, the lexicon loaded once) and serve every question
    until Ctrl+C. A stopped Neo4j fails here at start-up (exit 3); Ollama errors are shown per
    question in the page."""
    from insuregraph.evaluation.goldset import golden_set
    from insuregraph.rag.generate import OllamaChat
    from insuregraph.rag.systems import BaselineSystem, HybridSystem
    from insuregraph.rag.systems import Settings as SystemSettings
    from insuregraph.ui.server import App, serve

    neo = settings.neo4j.require()
    assert neo.database is not None
    dataset = _validated_dataset(args, settings, with_shacl=False)
    if dataset is None:
        return EXIT_DATA_INVALID
    examples, seen = [], set()
    for case in golden_set(args.corpus, args.pack, dataset, expectations="graph"):
        if case.question not in seen:
            seen.add(case.question)
            examples.append({"id": case.case_id, "question": case.question})
    chat = OllamaChat(model=args.llm_model or settings.llm_model, url=settings.ollama_url)
    driver = open_driver(neo)
    try:
        shared = SystemSettings(driver, neo.database, _embedder(args, settings), chat, args.k,
                                args.threshold, args.fetch,
                                as_of=_snapshot(args, settings))  # fmt: skip
        hybrid = HybridSystem(shared)
        systems = {"baseline": BaselineSystem(shared), "hybrid": hybrid,
                   "hybrid-v2": HybridSystem(shared, hybrid.lexicon, variant="v2")}  # fmt: skip
        # The page shows two systems with plain labels; "hybrid" (v1) stays in the API and in
        # eval compare, where it attributes changes to v2's fixes (learner, after M14).
        shown = [{"name": "baseline", "label": "Baseline (RAG)"},
                 {"name": "hybrid-v2", "label": "Hybrid-v2 (GraphRAG + RAG)"}]  # fmt: skip
        info = {"systems": shown, "all_systems": list(systems), "examples": examples,
                "settings": {"k": args.k, "threshold": args.threshold, "fetch": args.fetch,
                             "llm_model": chat.model, "as_of": str(shared.as_of)}}  # fmt: skip
        serve(App(systems, args.corpus, info, service_error, chat=chat), args.port)
    finally:
        driver.close()
    return EXIT_OK


def cmd_rag_context(args: argparse.Namespace, settings: Settings) -> int:
    """Entities in a question and the graph facts (with paths) they lead to (M13a, read-only)."""
    from insuregraph.rag.entities import load_lexicon, resolve
    from insuregraph.rag.graph_context import build_context

    neo = settings.neo4j.require()
    assert neo.database is not None
    driver = open_driver(neo)
    try:
        resolution = resolve(args.question, load_lexicon(driver, neo.database))
        ctx = build_context(driver, neo.database, resolution,
                            principal=Principal.parse(args.principal),
                            as_of=_snapshot(args, settings))  # fmt: skip
        retrieval = None
        if args.retrieve:
            from insuregraph.rag.hybrid import hybrid_retrieve

            retrieval = hybrid_retrieve(driver, neo.database, _embedder(args, settings), ctx)
    finally:
        driver.close()
    print(f"Question: {args.question}")
    print(f"Asked as: {args.principal}")
    print("Entities:")
    for note in resolution.notes or ("none resolved",):
        print(f"  - {note}")
    if resolution.versions:
        print(f"  - versions named: {', '.join(map(str, resolution.versions))}")
    print(f"Scope for retrieval: {', '.join(ctx.scope) or '—'} ({ctx.scope_reason})")
    print(f"Graph facts: {len(ctx.facts)}")
    for f in ctx.facts:
        print(f"  {f.fid:<4} {f.text}")
        print(f"       path: {f.path}")
    for note in ctx.notes:
        print(f"  note: {note}")
    if retrieval is not None:
        from insuregraph.evaluation.retrieval import dedupe_by_clause

        print(f"Retrieval: {retrieval.mode}; relation cues: {', '.join(retrieval.cues) or '—'};"
              f" concepts named: {', '.join(retrieval.concepts) or '—'}")  # fmt: skip
        keys, scores = dedupe_by_clause(retrieval.hits)
        for i, (key, score) in enumerate(zip(keys[: args.k], scores, strict=False), start=1):
            why = retrieval.pins.get(key)
            source = f"graph: {why}" if why else "vector"
            print(f"  {i}. {key:<32} {score:.4f}  ({source})")
    return EXIT_OK


def cmd_neo4j_search(args: argparse.Namespace, settings: Settings) -> int:
    from insuregraph.graph.chunks import search
    from insuregraph.rag.embeddings import EmbeddingError

    neo = settings.neo4j.require()
    assert neo.database is not None
    driver = open_driver(neo)
    try:
        hits = search(driver, neo.database, _embedder(args, settings), args.query, args.k)
    except EmbeddingError as exc:
        print(f"Search failed: {exc}")
        return EXIT_USAGE
    finally:
        driver.close()
    for h in hits:
        pages = f"p.{h['page_start']}" + (
            f"-{h['page_end']}" if h["page_end"] != h["page_start"] else ""
        )
        body = h["text"].split("\n", 2)[-1].replace("\n", " / ")[:90]
        where = f"{h['doc_id']} v{h['version']} {h['clause_id']:<16} {pages:<6}"
        print(f"  {h['score']:.4f}  {where} {body}")
    return EXIT_OK


def _eval_retrieval_hybrid(args: argparse.Namespace, neo, cases: list, embedder,
                           settings: Settings) -> int:  # fmt: skip
    """Baseline and hybrid retrieval on the same cases, compared (M13b)."""
    from insuregraph.evaluation.hybrid_retrieval import CaseComparison, render_comparison
    from insuregraph.evaluation.retrieval import score_case, summarise
    from insuregraph.graph.chunks import search
    from insuregraph.rag.embeddings import EmbeddingError
    from insuregraph.rag.entities import load_lexicon, resolve
    from insuregraph.rag.graph_context import build_context
    from insuregraph.rag.hybrid import hybrid_retrieve

    driver = open_driver(neo)
    rows = []
    try:
        lexicon = load_lexicon(driver, neo.database)
        for c in cases:
            base = score_case(c, search(driver, neo.database, embedder, c.question, args.fetch))
            ctx = build_context(driver, neo.database, resolve(c.question, lexicon),
                                principal=Principal.parse(c.principal),
                                as_of=_snapshot(args, settings))  # fmt: skip
            ret = hybrid_retrieve(driver, neo.database, embedder, ctx, args.fetch)
            rows.append(CaseComparison(base, score_case(c, ret.hits), ctx, ret))
    except EmbeddingError as exc:
        print(f"Evaluation stopped: {exc}")
        return EXIT_USAGE
    finally:
        driver.close()
    base_s = summarise([r.baseline for r in rows])
    hyb_s = summarise([r.hybrid for r in rows])
    scoped = sum(1 for r in rows if r.retrieval.mode == "scoped")
    print(f"Golden set: {hyb_s['cases']} cases, {hyb_s['cases_with_evidence']} with gold "
          f"evidence; {scoped} scoped by the graph, {len(rows) - scoped} fell back")  # fmt: skip
    print(f"  {'metric':<12} {'baseline':>9} {'hybrid':>9}   (strict)")
    for m in ("precision@1", "recall@1", "recall@5", "recall@10", "mrr"):
        print(f"  {m:<12} {base_s['strict'][m]:>9.3f} {hyb_s['strict'][m]:>9.3f}")
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(render_comparison(rows, embedder.model, args.fetch),
                               encoding="utf-8")  # fmt: skip
        print(f"Wrote {args.report}")
    return EXIT_OK


def cmd_eval_retrieval(args: argparse.Namespace, settings: Settings) -> int:
    from insuregraph.evaluation.goldset import golden_set
    from insuregraph.evaluation.retrieval import render_report, score_case, summarise
    from insuregraph.graph.chunks import index_name, search
    from insuregraph.rag.embeddings import EmbeddingError

    neo = settings.neo4j.require()
    assert neo.database is not None
    dataset = _validated_dataset(args, settings, with_shacl=False)
    if dataset is None:
        return EXIT_DATA_INVALID
    cases = golden_set(args.corpus, args.pack, dataset)
    embedder = _embedder(args, settings)
    if args.system == "hybrid":
        return _eval_retrieval_hybrid(args, neo, cases, embedder, settings)
    driver = open_driver(neo)
    try:
        results = [score_case(c, search(driver, neo.database, embedder, c.question, args.fetch))
                   for c in cases]  # fmt: skip
    except EmbeddingError as exc:
        print(f"Evaluation stopped: {exc}")
        return EXIT_USAGE
    finally:
        driver.close()
    s = summarise(results)
    print(f"Golden set: {s['cases']} cases, {s['cases_with_evidence']} with gold evidence")
    for m in ("recall@1", "recall@5", "recall@10", "mrr"):
        print(f"  {m:<10} strict {s['strict'][m]:.3f}   version-blind {s['blind'][m]:.3f}")
    for label, key in (("answerable", "top_score_answerable"),
                       ("should abstain", "top_score_unanswerable")):  # fmt: skip
        g = s[key]
        print(
            f"  top-1 score {label:<15} min {g['min']:.4f} mean {g['mean']:.4f} max {g['max']:.4f}"
        )
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            render_report(results, embedder.model, index_name(embedder.model), args.fetch),
            encoding="utf-8",
        )
        print(f"Wrote {args.report}")
    return EXIT_OK


def cmd_extract(args: argparse.Namespace, settings: Settings) -> int:
    """Extract concept and product links from every clause and score them on the gold (M11)."""
    from insuregraph.evaluation.extraction import (
        load_gold,
        render_extraction_report,
        restrict,
        score_extraction,
    )
    from insuregraph.extraction.clauses import load_clauses
    from insuregraph.extraction.llm import LlmExtractor, ollama_chat
    from insuregraph.extraction.model import save_extraction
    from insuregraph.extraction.rules import extract_rules
    from insuregraph.rag.generate import GenerationError

    dataset = _validated_dataset(args, settings, with_shacl=False)
    if dataset is None:
        return EXIT_DATA_INVALID
    names = {str(p.product_id): str(p.product_name) for p in dataset.products}
    gold = load_gold(args.corpus)
    records = load_clauses(args.corpus)
    if args.limit is not None:
        records = records[: args.limit]
        gold = restrict(gold, {r.key for r in records})
        print(f"Partial run: the first {len(records)} clauses; scores cover only those.")
    if args.method == "rules":
        extraction = extract_rules(records, gold.vocabulary, names)
    else:
        model = args.llm_model or settings.llm_model

        def progress(i: int, n: int, key: str) -> None:
            if i == n or i % 10 == 0:
                print(f"  [{i:>3}/{n}] {key}")

        extractor = LlmExtractor(ollama_chat(settings.ollama_url, model), names, progress)
        try:
            extraction = extractor.extract(records, gold.vocabulary)
        except GenerationError as exc:
            print(f"Extraction stopped: {exc}")
            return EXIT_USAGE
        st = extractor.stats
        print(f"  model {model}: {st['calls']} calls, {st['prompt_tokens']} tokens in / "
              f"{st['output_tokens']} out, {extractor.seconds:.0f} s")  # fmt: skip
    s = score_extraction(extraction, gold)
    print(
        f"Extraction ({args.method}): {len(records)} clauses, "
        f"{len(extraction.concepts)} concept links, {len(extraction.products)} product links"
    )
    for label, m in (("concepts, strict", s.concepts_strict),
                     ("concepts, any relation", s.concepts_any_relation),
                     ("products, all", s.products),
                     ("products, shared docs", s.products_multi)):  # fmt: skip
        p = "—" if m.precision is None else f"{m.precision:.3f}"
        f1 = "—" if m.f1 is None else f"{m.f1:.3f}"
        print(f"  {label:<23} precision {p}  recall {m.recall:.3f}  F1 {f1}")
    print(
        f"  links on administrative clauses {s.links_on_unannotated}; "
        f"outside the vocabulary {len(s.out_of_vocabulary)}; "
        f"review items {len(extraction.review)}"
    )
    if args.out is not None:
        save_extraction(extraction, args.out, args.method)
        print(f"Wrote {args.out}")
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(render_extraction_report(extraction, gold, args.method),
                               encoding="utf-8")  # fmt: skip
        print(f"Wrote {args.report}")
    return EXIT_OK


DEFAULT_EXTRACTIONS = (Path("build/extraction/llm.json"), Path("build/extraction/rules.json"))


def _saved_extractions(paths: list[Path] | None):
    """method → (Extraction, file bytes) for each saved extraction; None if one is missing."""
    import json

    from insuregraph.extraction.model import load_extraction

    loaded = {}
    for path in paths or DEFAULT_EXTRACTIONS:
        if not path.is_file():
            print(f"No extraction at {path}; run `insuregraph extract … --out {path}` first.")
            return None
        raw = path.read_bytes()
        method = json.loads(raw).get("method", path.stem)
        loaded[method] = (load_extraction(path), raw)
    return loaded


def _resolve_saved(loaded, inv, product_ids):
    """The same resolution `insuregraph resolve` reports, for every consumer (M11, M12c)."""
    from insuregraph.extraction.resolve import resolve

    classes = {inv.local(c.iri): c.iri for c in inv.classes}
    return resolve({m: ex for m, (ex, _) in loaded.items()}, classes, product_ids)


def cmd_resolve(args: argparse.Namespace, settings: Settings) -> int:
    """Combine saved extractions, resolve links to IRIs, and list what needs review (M11)."""
    from insuregraph.evaluation.extraction import (
        load_gold,
        render_resolution_report,
        score_extraction,
    )
    from insuregraph.extraction.resolve import review_yield, save_resolution

    loaded = _saved_extractions(args.extraction)
    if loaded is None:
        return EXIT_USAGE
    extractions = {m: ex for m, (ex, _) in loaded.items()}
    dataset = _validated_dataset(args, settings, with_shacl=False)
    if dataset is None:
        return EXIT_DATA_INVALID
    inv = build_inventory(load_ontology(DEFAULT_ONTOLOGY))
    resolution = _resolve_saved(loaded, inv, (str(p.product_id) for p in dataset.products))
    gold = load_gold(args.corpus)
    s = score_extraction(resolution.accepted(), gold)
    methods = tuple(sorted(extractions))
    print(f"Resolution ({' + '.join(methods)}): {len(resolution.concepts)} concept links and "
          f"{len(resolution.products)} product links accepted, "
          f"{len(resolution.review)} review items")  # fmt: skip
    for label, m in (("concepts, strict", s.concepts_strict),
                     ("concepts, any relation", s.concepts_any_relation),
                     ("products, all", s.products)):  # fmt: skip
        p = "—" if m.precision is None else f"{m.precision:.3f}"
        f1 = "—" if m.f1 is None else f"{m.f1:.3f}"
        print(f"  accepted {label:<23} precision {p}  recall {m.recall:.3f}  F1 {f1}")
    for kind, v in review_yield(resolution.review, gold.concepts).items():
        print(f"  review {kind:<15} {v['items']:>3} items, concept in gold {v['concept_in_gold']}, "
              f"gold relation offered {v['gold_relation_offered']}")  # fmt: skip
    if args.out is not None:
        save_resolution(resolution, args.out)
        print(f"Wrote {args.out}")
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(render_resolution_report(resolution, gold, methods),
                               encoding="utf-8")  # fmt: skip
        print(f"Wrote {args.report}")
    return EXIT_OK


def _eval_answers_hybrid(args: argparse.Namespace, settings: Settings, neo, dataset,
                         chat, embedder) -> int:  # fmt: skip
    """Baseline and hybrid GraphRAG answers on the same cases and expectations (M13c)."""
    import time

    from insuregraph.evaluation.answers import score_answer, summarise_answers
    from insuregraph.evaluation.goldset import golden_set
    from insuregraph.evaluation.hybrid_answers import render_answer_comparison
    from insuregraph.graph.chunks import search
    from insuregraph.rag.baseline import answer_question
    from insuregraph.rag.embeddings import EmbeddingError
    from insuregraph.rag.entities import load_lexicon, resolve
    from insuregraph.rag.generate import GenerationError
    from insuregraph.rag.graph_context import build_context
    from insuregraph.rag.hybrid import hybrid_retrieve
    from insuregraph.rag.hybrid_answer import answer_hybrid

    cases = golden_set(args.corpus, args.pack, dataset, expectations="graph")
    if args.only:
        cases = [c for c in cases if c.case_id in args.only or c.question_id in args.only]
        if not cases:
            raise ValueError(f"No cases match {args.only}")
        if args.report is not None:
            raise ValueError("--report needs every case (do not combine with --only)")
    if args.limit is not None:
        cases = cases[: args.limit]
    driver = open_driver(neo)
    baseline, hybrid = [], []
    try:
        lexicon = load_lexicon(driver, neo.database)
        for i, case in enumerate(cases, start=1):
            started = time.perf_counter()
            hits = search(driver, neo.database, embedder, case.question, args.fetch)
            base = answer_question(case.question, hits, chat, k=args.k, threshold=args.threshold)
            base.retrieval_seconds = time.perf_counter() - started
            baseline.append(score_answer(case, base))
            started = time.perf_counter()
            ctx = build_context(driver, neo.database, resolve(case.question, lexicon),
                                principal=Principal.parse(case.principal),
                                as_of=_snapshot(args, settings))  # fmt: skip
            ret = hybrid_retrieve(driver, neo.database, embedder, ctx, args.fetch)
            seconds = time.perf_counter() - started
            ans = answer_hybrid(ctx, ret, chat, k=args.k, threshold=args.threshold)
            ans.rag.retrieval_seconds = seconds
            hybrid.append((score_answer(case, ans.rag), ans))
            print(f"  [{i:>2}/{len(cases)}] {case.case_id:<10} baseline "
                  f"{baseline[-1].outcome:<19} hybrid {hybrid[-1][0].outcome:<19} "
                  f"({ret.mode})")  # fmt: skip
    except (EmbeddingError, GenerationError) as exc:
        print(f"Evaluation stopped: {exc}")
        return EXIT_USAGE
    finally:
        driver.close()
    b, h = summarise_answers(baseline), summarise_answers([s for s, _ in hybrid])
    print(f"Golden set: {h['cases']} cases (graph expectations), model {chat.model}, "
          f"k={args.k}, threshold={args.threshold}")  # fmt: skip
    print(f"  {'':<24} {'baseline':>9} {'hybrid':>9}")
    for label, key in (("abstention accuracy", "abstention_accuracy"),
                       ("fact recall", "fact_recall"),
                       ("citation recall strict", "citation_recall_strict"),
                       ("faithfulness proxy", "facts_supported")):  # fmt: skip
        print(f"  {label:<24} {_fmt3(b[key]):>9} {_fmt3(h[key]):>9}")
    for o in ("answered", "correct_abstain", "false_abstain", "unsupported_answer"):
        print(f"  {o:<24} {b['outcomes'][o]:>9} {h['outcomes'][o]:>9}")
    print(f"  {'invented citations':<24} {b['invented_citations']:>9} "
          f"{h['invented_citations']:>9}")  # fmt: skip
    print(f"  {'prompt tokens':<24} {b['prompt_tokens']:>9} {h['prompt_tokens']:>9}")
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(render_answer_comparison(
            baseline, hybrid, embed_model=embedder.model, llm_model=chat.model, k=args.k,
            threshold=args.threshold, fetch=args.fetch), encoding="utf-8")  # fmt: skip
        print(f"Wrote {args.report}")
    return EXIT_OK


DEFAULT_REVIEW = Path("corpus/gold/answer_review.csv")


def cmd_eval_compare(args: argparse.Namespace, settings: Settings) -> int:
    """Baseline vs hybrid per category, with regressions, repeatability and review (M14a)."""
    from insuregraph.evaluation import comparison as cmp
    from insuregraph.evaluation.access import AccessIndex
    from insuregraph.evaluation.answers import score_answer
    from insuregraph.evaluation.comparison_report import (
        comparison_json,
        git_state,
        graph_counts,
        ollama_digests,
        render_comparison,
    )
    from insuregraph.evaluation.goldset import golden_set
    from insuregraph.rag.embeddings import EmbeddingError
    from insuregraph.rag.generate import SEED, GenerationError, OllamaChat
    from insuregraph.rag.systems import BaselineSystem, HybridSystem
    from insuregraph.rag.systems import Settings as SystemSettings

    neo = settings.neo4j.require()
    assert neo.database is not None
    dataset = _validated_dataset(args, settings, with_shacl=False)
    if dataset is None:
        return EXIT_DATA_INVALID
    cases = golden_set(args.corpus, args.pack, dataset, expectations="graph")
    review = cmp.load_review(args.review)
    embedder = _embedder(args, settings)
    try:
        chat = OllamaChat(model=args.llm_model or settings.llm_model, url=settings.ollama_url)
    except GenerationError as exc:
        print(f"Comparison stopped: {exc}")
        return EXIT_USAGE
    driver = open_driver(neo)
    runs = []
    try:
        shared = SystemSettings(driver, neo.database, embedder, chat, args.k, args.threshold,
                                args.fetch, as_of=_snapshot(args, settings))  # fmt: skip
        # one request-log line per answer would bury the progress lines; the report has it all
        logging.getLogger("insuregraph.rag.request").setLevel(logging.WARNING)
        lexicon = None
        systems = [BaselineSystem(shared)]
        for variant in ("v1", "v2"):  # hybrid v2 (M14a-2): v1 + two prompt rules + diff filter
            systems.append(HybridSystem(shared, lexicon, variant=variant))
            lexicon = systems[-1].lexicon
        inputs = {
            "code": git_state(), "golden_set_sha256": cmp.golden_set_sha256(cases)[:16],
            "cases": len(cases), "expectations": "graph (decision 1a)",
            "models": ollama_digests(settings.ollama_url, [chat.model, embedder.model]),
            "graph": graph_counts(driver, neo.database),
            "settings": {"k": args.k, "threshold": args.threshold, "fetch": args.fetch,
                         "as_of": str(shared.as_of),
                         "temperature": 0, "seed": SEED},
            "dataset": str(profiling.load_profile(args.data_dir or settings.data_dir)
                           .get("version", "unknown")),
        }  # fmt: skip
        access = AccessIndex.from_dataset(dataset)

        def score(case, rag):  # M10b scoring + the M14b leak check on what the model saw
            scored = score_answer(case, rag)
            seen = [text for _, text in rag.contexts] + [rag.answer]
            scored.leaked = access.leaks(Principal.parse(case.principal), seen)
            return scored

        for i in range(args.repeat):
            print(f"Run {i + 1} of {args.repeat}")
            runs.append(cmp.run_systems(cases, systems, score,
                                        progress=lambda line: print(f"  {line}")))  # fmt: skip
    except (EmbeddingError, GenerationError) as exc:
        print(f"Comparison stopped: {exc}")
        return EXIT_USAGE
    finally:
        driver.close()
    stab = cmp.stability(runs)
    first = runs[0]
    print(f"Per category, right outcomes ({' / '.join(first)}):")
    summaries = {s: cmp.category_summary(rows) for s, rows in first.items()}
    for cat, row in summaries["baseline"].items():
        cells = " / ".join(str(summaries[s][cat]["right"]) for s in first)
        print(f"  {cat:<26} {cells:>9}  of {row['cases']}")
    for ref, cand in cmp.comparison_pairs(list(first)):
        changes = cmp.compare(first[ref], first[cand])
        n_imp = sum(c.kind == "improvement" for c in changes)
        n_reg = sum(c.kind == "regression" for c in changes)
        print(f"{cand} vs {ref}: {n_imp} improvement(s), {n_reg} regression(s)")
        for c in changes:
            if c.kind == "regression":
                print(f"  regression {c.case_id} {c.metric}: {c.reference} → {c.candidate}")
    for name, rows in first.items():
        leaked = [f"{r.score.case.case_id}: {', '.join(r.score.leaked)}" for r in rows
                  if r.score.leaked]  # fmt: skip
        detail = f" ({'; '.join(leaked)})" if leaked else ""
        print(f"Access leaks {name}: {len(leaked)}{detail}")
    for s in stab:
        note = f" (unstable: {', '.join(s.unstable)})" if s.unstable else ""
        print(f"Repeatability {s.system}: {s.stable}/{s.total} stable over {len(runs)} run(s)"
              f"{note}")  # fmt: skip
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(render_comparison(runs, stab, inputs, review), encoding="utf-8")
        js = args.report.with_suffix(".json")
        js.write_text(comparison_json(runs, stab, inputs, review), encoding="utf-8")
        todo = cmp.review_template(first, review)
        template = args.report.parent / "answer_review_template.csv"
        cmp.write_review_template(template, todo)
        print(f"Wrote {args.report}, {js} and {template} ({len(todo)} answer(s) to review)")
    return EXIT_OK


def _fmt3(value: float | None) -> str:
    return "—" if value is None else f"{value:.3f}"


def cmd_eval_answers(args: argparse.Namespace, settings: Settings) -> int:
    """Run the baseline RAG pipeline on the golden set and score the answers (M10b)."""
    import time

    from insuregraph.evaluation.answers import render_answer_report, score_answer, summarise_answers
    from insuregraph.evaluation.goldset import golden_set
    from insuregraph.graph.chunks import search
    from insuregraph.rag.baseline import answer_question
    from insuregraph.rag.embeddings import EmbeddingError
    from insuregraph.rag.generate import GenerationError, OllamaChat

    neo = settings.neo4j.require()
    assert neo.database is not None
    dataset = _validated_dataset(args, settings, with_shacl=False)
    if dataset is None:
        return EXIT_DATA_INVALID
    cases = golden_set(args.corpus, args.pack, dataset)
    if args.limit is not None:
        cases = cases[: args.limit]
    embedder = _embedder(args, settings)
    try:
        chat = OllamaChat(model=args.llm_model or settings.llm_model, url=settings.ollama_url)
    except GenerationError as exc:
        print(f"Evaluation stopped: {exc}")
        return EXIT_USAGE
    if args.system == "hybrid":
        return _eval_answers_hybrid(args, settings, neo, dataset, chat, embedder)
    driver = open_driver(neo)
    results = []
    try:
        for i, case in enumerate(cases, start=1):
            started = time.perf_counter()
            hits = search(driver, neo.database, embedder, case.question, args.fetch)
            retrieval_seconds = time.perf_counter() - started
            answer = answer_question(case.question, hits, chat, k=args.k, threshold=args.threshold)
            answer.retrieval_seconds = retrieval_seconds
            scored = score_answer(case, answer)
            results.append(scored)
            print(f"  [{i:>2}/{len(cases)}] {case.case_id:<10} {scored.outcome:<19} "
                  f"{scored.seconds:5.1f} s")  # fmt: skip
    except (EmbeddingError, GenerationError) as exc:
        print(f"Evaluation stopped: {exc}")
        return EXIT_USAGE
    finally:
        driver.close()
    s = summarise_answers(results)
    o = s["outcomes"]
    print(f"Golden set: {s['cases']} cases, model {chat.model}, k={args.k}, "
          f"threshold={args.threshold}")  # fmt: skip
    print(f"  abstention accuracy {s['abstention_accuracy']:.3f}  (answered {o['answered']}, "
          f"correct abstain {o['correct_abstain']}, false abstain {o['false_abstain']}, "
          f"unsupported answer {o['unsupported_answer']})")  # fmt: skip
    for label, key in (("fact recall", "fact_recall"),
                       ("citation recall strict", "citation_recall_strict"),
                       ("citation recall blind", "citation_recall_blind"),
                       ("faithfulness proxy", "facts_supported")):  # fmt: skip
        value = s[key]
        print(f"  {label:<23} {'—' if value is None else f'{value:.3f}'}")
    print(f"  model calls {s['model_calls']}, tokens {s['prompt_tokens']} in / "
          f"{s['output_tokens']} out, {s['seconds_mean']:.1f} s per case")  # fmt: skip
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            render_answer_report(results, embed_model=embedder.model, llm_model=chat.model,
                                 k=args.k, threshold=args.threshold, fetch=args.fetch),
            encoding="utf-8",
        )  # fmt: skip
        print(f"Wrote {args.report}")
    return EXIT_OK


# --------------------------------------------------------------------------------------
# Parser
# --------------------------------------------------------------------------------------


def _add_chunk_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    p.add_argument("--data-dir", type=Path, default=None)
    p.add_argument("--ontology", type=Path, default=DEFAULT_ONTOLOGY)
    p.add_argument("--rendered", type=Path, default=DEFAULT_RENDER_OUT)
    p.add_argument("--max-chars", type=int, default=2000)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="insuregraph",
        description="InsureGraph — insurance knowledge graph learning project.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {_version()}")
    parser.add_argument(
        "--env-file", type=Path, default=Path(".env"), help="Default: .env (optional)"
    )
    parser.add_argument(
        "--log-level",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        default=None,
        help="Overrides INSUREGRAPH_LOG_LEVEL (default INFO)",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    p_profile = sub.add_parser("profile", help="Write the data-quality report")
    profiling.add_arguments(p_profile)
    p_profile.set_defaults(handler=cmd_profile)

    p_validate = sub.add_parser("validate", help="Run the source-data quality gate")
    p_validate.add_argument("--data-dir", type=Path, default=None, help="Default: data")
    p_validate.add_argument(
        "--as-of", type=date.fromisoformat, default=None, help="Default: profile snapshot_date"
    )
    p_validate.set_defaults(handler=cmd_validate)

    p_config = sub.add_parser("config", help="Inspect configuration")
    config_sub = p_config.add_subparsers(dest="config_command", required=True, metavar="ACTION")
    p_show = config_sub.add_parser("show", help="Show effective settings (secrets masked)")
    p_show.set_defaults(handler=cmd_config_show)

    p_ont = sub.add_parser("ontology", help="Inspect the OWL ontology and the data mapping")
    ont_sub = p_ont.add_subparsers(dest="ontology_command", required=True, metavar="ACTION")
    p_inv = ont_sub.add_parser("inventory", help="Write the ontology inventory report")
    p_inv.add_argument("--out", type=Path, default=Path("reports/ontology_inventory.md"))
    p_inv.set_defaults(handler=cmd_ontology_inventory)
    p_map = ont_sub.add_parser("mapping", help="Validate the source-to-ontology mapping")
    p_map.add_argument("--mapping", type=Path, default=DEFAULT_MAPPING)
    p_map.set_defaults(handler=cmd_ontology_mapping)
    for p in (p_inv, p_map):
        p.add_argument("--ontology", type=Path, default=DEFAULT_ONTOLOGY)
    p_rel = ont_sub.add_parser("release", help="Rebuild the ontology files from base + additions")
    p_rel.add_argument("--base", type=Path, default=ARCHIVE / "v1.1.0" / "insuregraph.owl.ttl")
    p_rel.add_argument(
        "--additions", type=Path, nargs="+", default=[CHANGES / "v1.2.0-additions.ttl"]
    )
    p_rel.add_argument("--out-dir", type=Path, default=Path("ontology"))
    p_rel.add_argument("--check", action="store_true", help="Only report whether files are current")
    p_rel.set_defaults(handler=cmd_ontology_release)

    p_neo = sub.add_parser("neo4j", help="Neo4j operations")
    neo_sub = p_neo.add_subparsers(dest="neo4j_command", required=True, metavar="ACTION")
    p_check = neo_sub.add_parser("check", help="Read-only connection check and inventory")
    p_check.set_defaults(handler=cmd_neo4j_check)
    p_load = neo_sub.add_parser("load", help="Validate, then load the dataset idempotently")
    p_load.add_argument("--data-dir", type=Path, default=None)
    p_load.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    p_load.add_argument("--dry-run", action="store_true", help="Validate and plan; write nothing")
    p_load.set_defaults(handler=cmd_neo4j_load)
    p_verify = neo_sub.add_parser("verify", help="Read-only reconciliation with the dataset")
    p_verify.add_argument("--data-dir", type=Path, default=None)
    p_verify.set_defaults(handler=cmd_neo4j_verify)
    p_golden = neo_sub.add_parser("golden", help="Run the query pack against the graph")
    p_golden.add_argument("--data-dir", type=Path, default=None)
    p_golden.add_argument("--pack", type=Path, default=DEFAULT_PACK_DIR)
    p_golden.add_argument("--only", nargs="+", metavar="ID", help="e.g. GQ-001 EX-003")
    p_golden.add_argument(
        "--report", type=Path, default=None, help="Write the Markdown report if all cases match"
    )
    p_golden.set_defaults(handler=cmd_neo4j_golden)
    for name, handler, helptext in (
        ("load-docs", cmd_neo4j_load_docs, "Load the parsed document graph (idempotent)"),
        ("verify-docs", cmd_neo4j_verify_docs, "Read-only reconciliation of the document graph"),
    ):
        p_doc = neo_sub.add_parser(name, help=helptext)
        p_doc.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
        p_doc.add_argument("--data-dir", type=Path, default=None)
        p_doc.add_argument("--ontology", type=Path, default=DEFAULT_ONTOLOGY)
        p_doc.add_argument("--rendered", type=Path, default=DEFAULT_RENDER_OUT)
        if name == "load-docs":
            p_doc.add_argument("--dry-run", action="store_true", help="Validate and plan only")
        p_doc.set_defaults(handler=handler)
    for name, handler, helptext in (
        ("link-policies", cmd_neo4j_link_policies,
         "GOVERNED_BY: each policy to the wording in force at its issue date (M12b)"),
        ("verify-policy-links", cmd_neo4j_verify_policy_links,
         "Read-only checks of the GOVERNED_BY edges"),
        ("link-concepts", cmd_neo4j_link_concepts,
         "Concepts and accepted clause links with provenance (M12c)"),
        ("verify-concept-links", cmd_neo4j_verify_concept_links,
         "Read-only checks of the concept links and the acceptance traversal"),
        ("golden-links", cmd_neo4j_golden_links,
         "Run the link query pack (queries/links) against the graph (M12d)"),
    ):  # fmt: skip
        p_link = neo_sub.add_parser(name, help=helptext)
        p_link.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
        p_link.add_argument("--data-dir", type=Path, default=None)
        p_link.add_argument("--ontology", type=Path, default=DEFAULT_ONTOLOGY)
        if name.endswith("concept-links") or name in ("link-concepts", "golden-links"):
            p_link.add_argument("--extraction", type=Path, action="append", default=None,
                                help="A saved extraction (repeatable); default: build/extraction/"
                                     "llm.json and rules.json")  # fmt: skip
        if name in ("link-policies", "link-concepts"):
            p_link.add_argument("--dry-run", action="store_true", help="Derive and plan only")
        if name == "golden-links":
            p_link.add_argument("--pack", type=Path, default=Path("queries/links"))
        p_link.set_defaults(handler=handler)
    p_emb = neo_sub.add_parser("embed", help="Load chunks, embed locally, build vector index")
    p_emb.add_argument("--dry-run", action="store_true", help="Plan only; no writes, no embedding")
    p_vemb = neo_sub.add_parser("verify-embeddings", help="Read-only chunk/embedding checks")
    p_search = neo_sub.add_parser("search", help="Nearest chunks to a query (read-only)")
    p_search.add_argument("query")
    p_search.add_argument("-k", type=int, default=5)
    for p in (p_emb, p_vemb, p_search):
        p.add_argument("--model", default=None, help="Default: EMBEDDING_MODEL (bge-m3)")
    p_emb.set_defaults(handler=cmd_neo4j_embed)
    p_vemb.set_defaults(handler=cmd_neo4j_verify_embeddings)
    p_search.set_defaults(handler=cmd_neo4j_search)
    for p in (p_emb, p_vemb):
        _add_chunk_args(p)

    p_corpus = sub.add_parser("corpus", help="Synthetic document corpus")
    corpus_sub = p_corpus.add_subparsers(dest="corpus_command", required=True, metavar="ACTION")
    p_cv = corpus_sub.add_parser("validate", help="Validate catalog, sources and gold links")
    p_cv.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    p_cv.add_argument("--data-dir", type=Path, default=None)
    p_cv.add_argument("--ontology", type=Path, default=DEFAULT_ONTOLOGY)
    p_cv.set_defaults(handler=cmd_corpus_validate)
    p_cr = corpus_sub.add_parser("render", help="Render HTML/DOCX/PDF (ground truth stripped)")
    p_cr.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    p_cr.add_argument("--data-dir", type=Path, default=None)
    p_cr.add_argument("--ontology", type=Path, default=DEFAULT_ONTOLOGY)
    p_cr.add_argument("--out", type=Path, default=DEFAULT_RENDER_OUT)
    p_cr.add_argument("--formats", nargs="+", choices=FORMATS, default=list(FORMATS))
    p_cr.set_defaults(handler=cmd_corpus_render)
    p_cp = corpus_sub.add_parser("parse", help="Parse rendered files; score against the source")
    p_cp.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    p_cp.add_argument("--data-dir", type=Path, default=None)
    p_cp.add_argument("--ontology", type=Path, default=DEFAULT_ONTOLOGY)
    p_cp.add_argument("--rendered", type=Path, default=DEFAULT_RENDER_OUT)
    p_cp.add_argument("--formats", nargs="+", choices=PARSE_FORMATS, default=list(PARSE_FORMATS))
    p_cp.add_argument("--report", type=Path, default=None, help="e.g. reports/document_parsing.md")
    p_cp.set_defaults(handler=cmd_corpus_parse)
    p_ck = corpus_sub.add_parser("chunks", help="Build clause chunks and report statistics")
    p_ck.add_argument("--report", type=Path, default=None, help="e.g. reports/chunk_statistics.md")
    _add_chunk_args(p_ck)
    p_ck.set_defaults(handler=cmd_corpus_chunks)

    p_eval = sub.add_parser("eval", help="Evaluate retrieval and answers on the golden set")
    eval_sub = p_eval.add_subparsers(dest="eval_command", required=True, metavar="ACTION")
    p_er = eval_sub.add_parser("retrieval", help="Vector retrieval metrics (no LLM)")
    p_er.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    p_er.add_argument("--pack", type=Path, default=DEFAULT_PACK_DIR)
    p_er.add_argument("--data-dir", type=Path, default=None)
    p_er.add_argument("--model", default=None, help="Default: EMBEDDING_MODEL (bge-m3)")
    p_er.add_argument("--fetch", type=int, help="Chunks fetched per question (default RAG_FETCH)")
    p_er.add_argument("--report", type=Path, default=None, help="e.g. reports/retrieval_eval.md")
    p_er.add_argument("--system", choices=("vector", "hybrid"), default="vector",
                      help="hybrid: compare the baseline with hybrid GraphRAG (M13b)")  # fmt: skip
    p_er.set_defaults(handler=cmd_eval_retrieval)
    p_ea = eval_sub.add_parser("answers", help="Baseline RAG answers and answer metrics (LLM)")
    p_ea.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    p_ea.add_argument("--pack", type=Path, default=DEFAULT_PACK_DIR)
    p_ea.add_argument("--data-dir", type=Path, default=None)
    p_ea.add_argument("--model", default=None, help="Embedding model. Default: EMBEDDING_MODEL")
    p_ea.add_argument("--llm-model", default=None, help="Default: LLM_MODEL (qwen3.5:9b)")
    p_ea.add_argument("--fetch", type=int, help="Chunks fetched per question (default RAG_FETCH)")
    p_ea.add_argument("--k", type=int, help="Clauses given to the model (default RAG_K)")
    p_ea.add_argument("--threshold", type=float,
                      help="Abstain below this top-1 score (default RAG_THRESHOLD)")  # fmt: skip
    p_ea.add_argument(
        "--limit", type=int, default=None, help="Only the first N cases (a quick run)"
    )
    p_ea.add_argument("--report", type=Path, default=None, help="e.g. reports/answer_eval.md")
    p_ea.add_argument("--system", choices=("vector", "hybrid"), default="vector",
                      help="hybrid: baseline and hybrid GraphRAG in one run (M13c)")  # fmt: skip
    p_ea.add_argument("--only", action="append", default=None, metavar="ID",
                      help="Hybrid only: these questions/cases (GQ-016#2)")  # fmt: skip
    p_ea.set_defaults(handler=cmd_eval_answers)
    p_ec = eval_sub.add_parser(
        "compare", help="Baseline vs hybrid per category, regressions, repeatability (M14)"
    )
    p_ec.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    p_ec.add_argument("--pack", type=Path, default=DEFAULT_PACK_DIR)
    p_ec.add_argument("--data-dir", type=Path, default=None)
    p_ec.add_argument("--model", default=None, help="Embedding model. Default: EMBEDDING_MODEL")
    p_ec.add_argument("--llm-model", default=None, help="Default: LLM_MODEL (qwen3.5:9b)")
    p_ec.add_argument("--fetch", type=int, help="Chunks fetched per question (default RAG_FETCH)")
    p_ec.add_argument("--k", type=int, help="Clauses given to the model (default RAG_K)")
    p_ec.add_argument("--threshold", type=float, help="Answer threshold (default RAG_THRESHOLD)")
    p_ec.add_argument("--repeat", type=int, default=1, help="Runs, to measure repeatability")
    p_ec.add_argument("--review", type=Path, default=DEFAULT_REVIEW,
                      help="Learner verdicts per answer (decision 3a)")  # fmt: skip
    p_ec.add_argument("--report", type=Path, default=None, help="e.g. reports/comparison.md")
    p_ec.set_defaults(handler=cmd_eval_compare)

    p_ex = sub.add_parser("extract", help="Extract concept and product links from clauses (M11)")
    p_ex.add_argument("--method", choices=("rules", "llm"), default="rules",
                      help="rules: cue phrases and a term list (the baseline); "
                           "llm: local LLM with a closed-vocabulary schema")  # fmt: skip
    p_ex.add_argument("--llm-model", default=None, help="Default: LLM_MODEL (qwen3.5:9b)")
    p_ex.add_argument(
        "--limit", type=int, default=None, help="Only the first N clauses, scored on those only"
    )
    p_ex.add_argument(
        "--out", type=Path, default=None, help="Save the extraction as JSON (for resolution)"
    )
    p_ex.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    p_ex.add_argument("--data-dir", type=Path, default=None)
    p_ex.add_argument("--report", type=Path, default=None, help="e.g. reports/extraction_rules.md")
    p_ex.set_defaults(handler=cmd_extract)

    p_rs = sub.add_parser("resolve", help="Resolve extracted links to IRIs, with review (M11)")
    p_rs.add_argument(
        "--extraction", type=Path, action="append", default=None,
        help="A saved extraction (repeatable). Default: build/extraction/llm.json and rules.json",
    )  # fmt: skip
    p_rs.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    p_rs.add_argument("--data-dir", type=Path, default=None)
    p_rs.add_argument("--out", type=Path, default=None, help="e.g. build/extraction/resolved.json")
    p_rs.add_argument(
        "--report", type=Path, default=None, help="e.g. reports/extraction_resolved.md"
    )
    p_rs.set_defaults(handler=cmd_resolve)

    p_rag = sub.add_parser("rag", help="Hybrid GraphRAG (M13)")
    rag_sub = p_rag.add_subparsers(dest="rag_command", required=True, metavar="ACTION")
    p_ctx = rag_sub.add_parser(
        "context", help="Resolve a question's entities; show graph facts and paths (read-only)"
    )
    p_ctx.add_argument("question")
    p_ctx.add_argument("--as", dest="principal", default="staff", metavar="PRINCIPAL",
                       help="Who asks: staff (default) or customer:CUST0001 (M14b)")  # fmt: skip
    p_ctx.add_argument("--retrieve", action="store_true",
                       help="Also run hybrid retrieval (M13b)")  # fmt: skip
    p_ctx.add_argument("-k", type=int, help="Clauses to show with --retrieve (default RAG_K)")
    p_ctx.add_argument("--model", default=None, help="Default: EMBEDDING_MODEL (bge-m3)")
    p_ctx.set_defaults(handler=cmd_rag_context)
    p_ask = rag_sub.add_parser("ask", help="Answer one question with citations (M14c; LLM)")
    p_ask.add_argument("question")
    p_ask.add_argument("--as", dest="principal", default="staff", metavar="PRINCIPAL",
                       help="Who asks: staff (default) or customer:CUST0001")  # fmt: skip
    p_ask.add_argument("--system", choices=("baseline", "hybrid", "hybrid-v2"),
                       default="hybrid-v2", help="Default: hybrid-v2 (best in M14a)")  # fmt: skip
    p_ask.add_argument("--k", type=int, help="Clauses given to the model (default RAG_K)")
    p_ask.add_argument("--threshold", type=float, help="Default RAG_THRESHOLD")
    p_ask.add_argument("--fetch", type=int, help="Default RAG_FETCH")
    p_ask.add_argument("--model", default=None, help="Default: EMBEDDING_MODEL (bge-m3)")
    p_ask.add_argument("--llm-model", default=None, help="Default: LLM_MODEL")
    p_ask.set_defaults(handler=cmd_rag_ask)

    p_ui = sub.add_parser("ui", help="Local chat page: baseline | hybrid | hybrid-v2 with evidence")
    p_ui.add_argument("--port", type=int, default=8765, help="Port on 127.0.0.1 (default 8765)")
    p_ui.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    p_ui.add_argument("--pack", type=Path, default=DEFAULT_PACK_DIR)
    p_ui.add_argument("--data-dir", type=Path, default=None)
    p_ui.add_argument("--k", type=int, help="Clauses given to the model (default RAG_K)")
    p_ui.add_argument("--threshold", type=float, help="Default RAG_THRESHOLD")
    p_ui.add_argument("--fetch", type=int, help="Default RAG_FETCH")
    p_ui.add_argument("--model", default=None, help="Default: EMBEDDING_MODEL (bge-m3)")
    p_ui.add_argument("--llm-model", default=None, help="Default: LLM_MODEL")
    p_ui.set_defaults(handler=cmd_ui)
    p_rdf = sub.add_parser("rdf", help="Build the RDF data graph")
    rdf_sub = p_rdf.add_subparsers(dest="rdf_command", required=True, metavar="ACTION")
    p_build = rdf_sub.add_parser("build", help="Gate the data, then build Turtle + report")
    p_build.add_argument("--data-dir", type=Path, default=None)
    p_build.add_argument("--as-of", type=date.fromisoformat, default=None)
    p_build.add_argument("--ontology", type=Path, default=DEFAULT_ONTOLOGY)
    p_build.add_argument("--mapping", type=Path, default=DEFAULT_MAPPING)
    p_build.add_argument("--out", type=Path, default=Path("build/rdf/insuregraph-data.ttl"))
    p_build.add_argument("--report", type=Path, default=Path("reports/rdf_build_summary.md"))
    p_build.set_defaults(handler=cmd_rdf_build)
    p_val = rdf_sub.add_parser("validate", help="Validate a data graph with SHACL")
    p_val.add_argument("--data", type=Path, default=Path("build/rdf/insuregraph-data.ttl"))
    p_val.add_argument("--shapes", type=Path, default=DEFAULT_SHAPES)
    p_val.add_argument(
        "--report-dir",
        type=Path,
        default=None,
        help="Also write shacl_validation_report.md/.json here (e.g. reports)",
    )
    p_val.set_defaults(handler=cmd_rdf_validate)
    p_links = rdf_sub.add_parser("links", help="The M12 links as RDF, validated with SHACL (M12d)")
    p_links.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    p_links.add_argument("--data-dir", type=Path, default=None)
    p_links.add_argument("--ontology", type=Path, default=DEFAULT_ONTOLOGY)
    p_links.add_argument("--mapping", type=Path, default=DEFAULT_MAPPING)
    p_links.add_argument("--extraction", type=Path, action="append", default=None,
                         help="A saved extraction (repeatable); default: build/extraction/"
                              "llm.json and rules.json")  # fmt: skip
    p_links.add_argument("--shapes", type=Path, default=DEFAULT_LINK_SHAPES)
    p_links.add_argument("--out", type=Path, default=Path("build/rdf/insuregraph-links.ttl"))
    p_links.add_argument("--report-dir", type=Path, default=None,
                         help="Also write link_validation_report.md/.json here")  # fmt: skip
    p_links.set_defaults(handler=cmd_rdf_links)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        settings = load_settings(env_file=args.env_file)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    # RAG flags left unset take the configured value (M14c): one source of truth for k etc.
    for flag, value in (("k", settings.rag_k), ("threshold", settings.rag_threshold),
                        ("fetch", settings.rag_fetch)):  # fmt: skip
        if hasattr(args, flag) and getattr(args, flag) is None:
            setattr(args, flag, value)
    configure_logging(args.log_level or settings.log_level, secrets=settings.secrets())
    logger.debug("Running command %r", args.command)
    try:
        return int(args.handler(args, settings))
    except (ConfigError, FileNotFoundError, ValueError) as exc:
        logger.error("%s", exc)
        return EXIT_USAGE
    except Exception as exc:
        message = service_error(exc)
        if message is None:
            raise
        logger.debug("Service error", exc_info=True)  # the traceback, only with --log-level DEBUG
        print(f"Service unavailable: {message}", file=sys.stderr)
        return EXIT_UNAVAILABLE


if __name__ == "__main__":
    raise SystemExit(main())
