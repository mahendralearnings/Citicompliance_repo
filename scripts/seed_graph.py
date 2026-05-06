"""
CitiCompli — Graph Seed Script (Dev / Demo Data)

Populates Neo4j with a realistic Basel III / CCAR regulatory scenario.
This is what you run to have a working demo without real client data.

Scenario: Fed issues updated capital adequacy guidance (Basel III Article 47 update).
Impact chain:
  FED-2025-CAP-047
    → POL-CAPITAL-ADEQUACY-001   (Capital Adequacy Policy)
    → POL-STRESS-TESTING-001     (Stress Testing Policy)
    → CTL-CCAR-STRESS-001        (CCAR Stress Test Control)
    → CTL-CAPITAL-BUFFER-001     (Capital Buffer Monitoring)
    → RISK-CAPITAL-001           (Capital Adequacy Risk)
    → RISK-LIQUIDITY-001         (Liquidity Risk)
    → TEAM-CAPITAL-COMPLIANCE    (Capital Markets Compliance)

Run:
    uv run python scripts/seed_graph.py
"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from citicompli.graph.writer import (
    GraphWriter,
    RegulationNode,
    PolicyNode,
    ControlNode,
    RiskNode,
    TeamNode,
    ImpactRelationship,
)


def seed() -> None:
    print("Seeding CitiCompli knowledge graph...")

    with GraphWriter() as g:

        # ── Teams ──────────────────────────────────────────────────────────────
        teams = [
            TeamNode(id="TEAM-CAPITAL-COMPLIANCE", name="Capital Markets Compliance",
                     department="Risk & Compliance", compliance_lead="Sarah Chen"),
            TeamNode(id="TEAM-TREASURY-RISK",      name="Treasury Risk Management",
                     department="Treasury", compliance_lead="Raj Patel"),
            TeamNode(id="TEAM-CREDIT-RISK",        name="Credit Risk Analytics",
                     department="Risk Management", compliance_lead="James Okafor"),
        ]
        for team in teams:
            g.upsert_team(team)
            print(f"  Team: {team.name}")

        # ── Risks ──────────────────────────────────────────────────────────────
        risks = [
            RiskNode(id="RISK-CAPITAL-001", name="Capital Adequacy Risk",
                     category="compliance", severity="critical",
                     description="Risk of failing to maintain minimum capital ratios under Basel III"),
            RiskNode(id="RISK-LIQUIDITY-001", name="Liquidity Coverage Risk",
                     category="liquidity", severity="high",
                     description="Risk of insufficient HQLA to cover 30-day net cash outflows"),
            RiskNode(id="RISK-STRESS-001", name="Stress Test Accuracy Risk",
                     category="operational", severity="high",
                     description="Risk of inaccurate stress scenario modelling leading to inadequate capital buffers"),
        ]
        for risk in risks:
            g.upsert_risk(risk)
            print(f"  Risk: {risk.name} [{risk.severity}]")

        # ── Risk ownership ─────────────────────────────────────────────────────
        g.add_owned_by("RISK-CAPITAL-001",   "TEAM-CAPITAL-COMPLIANCE")
        g.add_owned_by("RISK-LIQUIDITY-001", "TEAM-TREASURY-RISK")
        g.add_owned_by("RISK-STRESS-001",    "TEAM-CAPITAL-COMPLIANCE")

        # ── Controls ───────────────────────────────────────────────────────────
        controls = [
            ControlNode(id="CTL-CCAR-STRESS-001", name="CCAR Annual Stress Test",
                        control_type="detective", frequency="annual",
                        description="Annual submission of stress test results to Federal Reserve under CCAR framework"),
            ControlNode(id="CTL-CAPITAL-BUFFER-001", name="Capital Buffer Daily Monitoring",
                        control_type="preventive", frequency="daily",
                        description="Daily monitoring of CET1, Tier 1, and Total Capital ratios against regulatory minimums"),
            ControlNode(id="CTL-LCR-REPORTING-001", name="LCR Monthly Reporting",
                        control_type="detective", frequency="monthly",
                        description="Monthly calculation and reporting of Liquidity Coverage Ratio to regulators"),
        ]
        for ctrl in controls:
            g.upsert_control(ctrl)
            print(f"  Control: {ctrl.name} [{ctrl.frequency}]")

        # ── Control → Risk mitigation ──────────────────────────────────────────
        g.add_mitigates("CTL-CCAR-STRESS-001",    "RISK-STRESS-001")
        g.add_mitigates("CTL-CCAR-STRESS-001",    "RISK-CAPITAL-001")
        g.add_mitigates("CTL-CAPITAL-BUFFER-001", "RISK-CAPITAL-001")
        g.add_mitigates("CTL-LCR-REPORTING-001",  "RISK-LIQUIDITY-001")

        # ── Policies ───────────────────────────────────────────────────────────
        policies = [
            PolicyNode(id="POL-CAPITAL-ADEQUACY-001",
                       title="Capital Adequacy and Risk-Weighted Assets Policy",
                       owner_team="TEAM-CAPITAL-COMPLIANCE", status="active",
                       description="Governs minimum capital ratio requirements, RWA calculation, and buffer maintenance under Basel III"),
            PolicyNode(id="POL-STRESS-TESTING-001",
                       title="Enterprise Stress Testing and CCAR Policy",
                       owner_team="TEAM-CAPITAL-COMPLIANCE", status="active",
                       description="Defines stress testing methodology, scenarios, and CCAR submission process"),
            PolicyNode(id="POL-LIQUIDITY-MANAGEMENT-001",
                       title="Liquidity Risk Management and LCR Policy",
                       owner_team="TEAM-TREASURY-RISK", status="active",
                       description="Governs HQLA portfolio management and LCR compliance reporting"),
        ]
        for pol in policies:
            g.upsert_policy(pol)
            print(f"  Policy: {pol.title}")

        # ── Policy → Control enforcement ───────────────────────────────────────
        g.add_enforces("POL-CAPITAL-ADEQUACY-001", "CTL-CAPITAL-BUFFER-001")
        g.add_enforces("POL-STRESS-TESTING-001",   "CTL-CCAR-STRESS-001")
        g.add_enforces("POL-LIQUIDITY-MANAGEMENT-001", "CTL-LCR-REPORTING-001")

        # ── Regulation ─────────────────────────────────────────────────────────
        regulation = RegulationNode(
            id="FED-2025-CAP-047",
            title="Federal Reserve SR 25-4: Revised Capital Planning Standards for Large BHCs",
            source="FED",
            jurisdiction="US",
            effective_date="2025-01-01",
            summary=(
                "The Federal Reserve has revised capital planning standards for bank holding "
                "companies with $100B+ in assets, introducing enhanced stress scenario requirements "
                "under Basel III Article 47. Key changes include a 50bps increase in the CET1 minimum "
                "ratio, mandatory quarterly (previously annual) capital buffer monitoring, and expanded "
                "adverse scenario coverage in CCAR submissions."
            ),
            key_changes=[
                "CET1 minimum ratio increased from 4.5% to 5.0%",
                "Capital buffer monitoring frequency: annual → quarterly",
                "CCAR stress scenarios expanded to include climate risk",
                "LCR reporting granularity increased to weekly",
            ],
        )
        g.upsert_regulation(regulation)
        print(f"  Regulation: {regulation.title}")

        # ── Regulation → Policy impact relationships ────────────────────────────
        impacts = [
            ImpactRelationship(
                regulation_id="FED-2025-CAP-047",
                policy_id="POL-CAPITAL-ADEQUACY-001",
                impact_type="direct",
                rationale="CET1 ratio minimum increase directly triggers policy revision requirement",
            ),
            ImpactRelationship(
                regulation_id="FED-2025-CAP-047",
                policy_id="POL-STRESS-TESTING-001",
                impact_type="direct",
                rationale="Expanded CCAR stress scenarios require methodology update in stress testing policy",
            ),
            ImpactRelationship(
                regulation_id="FED-2025-CAP-047",
                policy_id="POL-LIQUIDITY-MANAGEMENT-001",
                impact_type="indirect",
                rationale="Weekly LCR reporting requirement indirectly triggers liquidity policy update",
            ),
        ]
        for impact in impacts:
            g.add_impacts(impact)
            print(f"  IMPACTS: {impact.regulation_id} → {impact.policy_id} [{impact.impact_type}]")

    print("\nSeed complete. Knowledge graph ready.")
    print("View in Neo4j Browser: http://localhost:7474")
    print("Try: MATCH (r:Regulation)-[:IMPACTS]->(p:Policy) RETURN r,p")


if __name__ == "__main__":
    seed()
