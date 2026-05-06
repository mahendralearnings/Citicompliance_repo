"""
CitiCompli — Knowledge Graph Entity Models + Neo4j Writer

This module:
1. Defines typed dataclasses for every graph entity
2. Provides a GraphWriter that upserts nodes and relationships
3. Provides an LLM-assisted EntityExtractor that reads a regulatory
   document and extracts entities + relationships for graph population

The graph is the heart of ADR-004. Without it, we have plain RAG.
With it, we can answer multi-hop compliance queries like:
  "Which controls are at risk because of this Fed rule?"
  = Regulation -[IMPACTS]-> Policy -[ENFORCES]-> Control   (2 hops)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import structlog
from neo4j import GraphDatabase, Driver
from openai import OpenAI

from citicompli.config import settings

log = structlog.get_logger(__name__)


# ─── Entity dataclasses ───────────────────────────────────────────────────────

@dataclass
class RegulationNode:
    id: str              # e.g. "FED-2025-CAP-047"
    title: str
    source: str          # RBI | FED | ECB | BIS | FINCEN
    jurisdiction: str
    effective_date: str | None
    summary: str         # LLM-generated 2-sentence summary
    key_changes: list[str] = field(default_factory=list)


@dataclass
class PolicyNode:
    id: str              # e.g. "POL-CAPITAL-ADEQUACY-001"
    title: str
    owner_team: str
    status: str = "active"   # active | under_review | superseded
    description: str = ""
    version: str = "1.0"


@dataclass
class ControlNode:
    id: str              # e.g. "CTL-CCAR-STRESS-TEST-001"
    name: str
    control_type: str    # preventive | detective | corrective
    frequency: str       # daily | monthly | quarterly | annual
    description: str = ""


@dataclass
class RiskNode:
    id: str              # e.g. "RISK-CAPITAL-001"
    name: str
    category: str        # credit | market | operational | liquidity | compliance
    severity: str        # critical | high | medium | low
    description: str = ""


@dataclass
class TeamNode:
    id: str              # e.g. "TEAM-CAPITAL-MARKETS-COMPLIANCE"
    name: str
    department: str
    compliance_lead: str = ""


@dataclass
class ImpactRelationship:
    """Regulation -[IMPACTS]-> Policy"""
    regulation_id: str
    policy_id: str
    impact_type: str     # direct | indirect
    rationale: str       # why this regulation impacts this policy


# ─── Graph writer ─────────────────────────────────────────────────────────────

class GraphWriter:
    """
    Upserts entities and relationships into Neo4j.
    All operations are idempotent — safe to re-run on same data.
    Uses MERGE so duplicate ingestion does not create duplicate nodes.
    """

    def __init__(self) -> None:
        self._driver: Driver = GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_user, settings.neo4j_password),
        )

    def close(self) -> None:
        self._driver.close()

    def __enter__(self) -> "GraphWriter":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    # ── Node upserts ──────────────────────────────────────────────────────────

    def upsert_regulation(self, node: RegulationNode) -> None:
        with self._driver.session() as session:
            session.run(
                """
                MERGE (r:Regulation {id: $id})
                SET r.title          = $title,
                    r.source         = $source,
                    r.jurisdiction   = $jurisdiction,
                    r.effective_date = $effective_date,
                    r.summary        = $summary,
                    r.key_changes    = $key_changes,
                    r.updated_at     = datetime()
                """,
                id=node.id, title=node.title, source=node.source,
                jurisdiction=node.jurisdiction, effective_date=node.effective_date,
                summary=node.summary, key_changes=node.key_changes,
            )
        log.info("graph_node_upserted", label="Regulation", id=node.id)

    def upsert_policy(self, node: PolicyNode) -> None:
        with self._driver.session() as session:
            session.run(
                """
                MERGE (p:Policy {id: $id})
                SET p.title       = $title,
                    p.owner_team  = $owner_team,
                    p.status      = $status,
                    p.description = $description,
                    p.version     = $version,
                    p.updated_at  = datetime()
                """,
                id=node.id, title=node.title, owner_team=node.owner_team,
                status=node.status, description=node.description, version=node.version,
            )
        log.info("graph_node_upserted", label="Policy", id=node.id)

    def upsert_control(self, node: ControlNode) -> None:
        with self._driver.session() as session:
            session.run(
                """
                MERGE (c:Control {id: $id})
                SET c.name         = $name,
                    c.control_type = $control_type,
                    c.frequency    = $frequency,
                    c.description  = $description,
                    c.updated_at   = datetime()
                """,
                id=node.id, name=node.name, control_type=node.control_type,
                frequency=node.frequency, description=node.description,
            )

    def upsert_risk(self, node: RiskNode) -> None:
        with self._driver.session() as session:
            session.run(
                """
                MERGE (r:Risk {id: $id})
                SET r.name        = $name,
                    r.category    = $category,
                    r.severity    = $severity,
                    r.description = $description,
                    r.updated_at  = datetime()
                """,
                id=node.id, name=node.name, category=node.category,
                severity=node.severity, description=node.description,
            )

    def upsert_team(self, node: TeamNode) -> None:
        with self._driver.session() as session:
            session.run(
                """
                MERGE (t:Team {id: $id})
                SET t.name             = $name,
                    t.department       = $department,
                    t.compliance_lead  = $compliance_lead,
                    t.updated_at       = datetime()
                """,
                id=node.id, name=node.name, department=node.department,
                compliance_lead=node.compliance_lead,
            )

    # ── Relationship upserts ──────────────────────────────────────────────────

    def add_impacts(self, rel: ImpactRelationship) -> None:
        """Regulation -[IMPACTS]-> Policy"""
        with self._driver.session() as session:
            session.run(
                """
                MATCH (r:Regulation {id: $reg_id})
                MATCH (p:Policy {id: $policy_id})
                MERGE (r)-[i:IMPACTS]->(p)
                SET i.impact_type = $impact_type,
                    i.rationale   = $rationale,
                    i.created_at  = datetime()
                """,
                reg_id=rel.regulation_id, policy_id=rel.policy_id,
                impact_type=rel.impact_type, rationale=rel.rationale,
            )
        log.info("graph_rel_upserted", type="IMPACTS", from_=rel.regulation_id, to=rel.policy_id)

    def add_enforces(self, policy_id: str, control_id: str) -> None:
        """Policy -[ENFORCES]-> Control"""
        with self._driver.session() as session:
            session.run(
                """
                MATCH (p:Policy {id: $policy_id})
                MATCH (c:Control {id: $control_id})
                MERGE (p)-[:ENFORCES]->(c)
                """,
                policy_id=policy_id, control_id=control_id,
            )

    def add_mitigates(self, control_id: str, risk_id: str) -> None:
        """Control -[MITIGATES]-> Risk"""
        with self._driver.session() as session:
            session.run(
                """
                MATCH (c:Control {id: $control_id})
                MATCH (r:Risk {id: $risk_id})
                MERGE (c)-[:MITIGATES]->(r)
                """,
                control_id=control_id, risk_id=risk_id,
            )

    def add_owned_by(self, risk_id: str, team_id: str) -> None:
        """Risk -[OWNED_BY]-> Team"""
        with self._driver.session() as session:
            session.run(
                """
                MATCH (r:Risk {id: $risk_id})
                MATCH (t:Team {id: $team_id})
                MERGE (r)-[:OWNED_BY]->(t)
                """,
                risk_id=risk_id, team_id=team_id,
            )

    def add_supersedes(self, new_reg_id: str, old_reg_id: str) -> None:
        """New Regulation -[SUPERSEDES]-> Old Regulation"""
        with self._driver.session() as session:
            session.run(
                """
                MATCH (new:Regulation {id: $new_id})
                MATCH (old:Regulation {id: $old_id})
                MERGE (new)-[:SUPERSEDES]->(old)
                SET old.status = 'superseded'
                """,
                new_id=new_reg_id, old_id=old_reg_id,
            )
