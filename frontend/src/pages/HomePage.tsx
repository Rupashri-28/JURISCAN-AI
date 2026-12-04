import {
  AlertTriangle,
  ArrowRight,
  BookOpen,
  Building2,
  CheckCircle2,
  ClipboardList,
  Database,
  FileText,
  Gavel,
  Lock,
  Scale,
  ScanLine,
  Search,
  ShieldAlert,
  ShieldCheck,
  Users,
} from "lucide-react"
import { Link } from "react-router-dom"

import { Button } from "@/components/ui/button"
import {
  Card,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { useAuth } from "@/lib/auth"
import { dashboardPathForRole } from "@/lib/roles"

const metrics = [
  { value: "4+ Acts", label: "Indian Statutory Frameworks", desc: "ICA 1872, Arbitration Act 1996, DPDP 2023 & Companies Act." },
  { value: "100%", label: "Enforceability Diligence", desc: "Checks against Section 23, 27, 28, 73 & 74 of the Contract Act." },
  { value: "Zero", label: "Generative Hallucinations", desc: "Deterministic, rule-based legal audit with cited legal provisions." },
  { value: "10x", label: "Faster First-Pass Review", desc: "Structured clause triage for Indian advocates & in-house counsel." },
]

const features = [
  {
    num: "I",
    icon: ScanLine,
    image: "/images/scales-legal-books.jpg",
    title: "Automated Clause Extraction & Segmentation",
    description:
      "Intelligently parses Indian commercial agreements, leases, and MSAs into discrete numbered clauses, schedules, and annexures.",
  },
  {
    num: "II",
    icon: ShieldCheck,
    image: "/images/emblem-ashoka-gold.jpg",
    title: "Indian Statutory Risk & Enforceability Engine",
    description:
      "Audits covenants against the Indian Contract Act, 1872—instantly flagging void non-competes (Sec 27) and unliquidated penalty traps (Sec 74).",
  },
  {
    num: "III",
    icon: Gavel,
    image: "/images/gavel-open-treatise.jpg",
    title: "Arbitration & Jurisdiction Vetting",
    description:
      "Detects unilateral sole arbitrator appointments invalid under Perkins Eastman, and clarifies seat versus venue conflicts under the Arbitration Act, 1996.",
  },
  {
    num: "IV",
    icon: Database,
    image: "/images/ashoka-chakra-maroon.jpg",
    title: "DPDP Act, 2023 Compliance & Audit Logs",
    description:
      "Evaluates data fiduciary covenants and vendor data processing terms against the Digital Personal Data Protection Act with encrypted audit logging.",
  },
]

const steps = [
  {
    num: "01",
    icon: FileText,
    title: "Upload Agreement",
    text: "Ingest PDF, DOCX, or scanned text of any commercial contract under Indian jurisdiction into your secure vault.",
  },
  {
    num: "02",
    icon: ScanLine,
    title: "Deterministic Statutory Scan",
    text: "Rule-based legal engines evaluate clauses against Indian statutory bars, Supreme Court precedents, and market standards.",
  },
  {
    num: "03",
    icon: Scale,
    title: "Review & Consult Counsel",
    text: "Inspect plain-language risk findings, copy counter-clauses, or escalate high-stakes cases directly to empanelled advocates.",
  },
]

const audiences = [
  {
    icon: Building2,
    title: "Corporate Legal & In-House Counsel",
    text: "Standardize contract review across procurement, enforce standard operating playbooks, and protect against unilateral indemnity exposures.",
  },
  {
    icon: Users,
    title: "Advocates, Law Firms & Solos",
    text: "Accelerate title diligence, lease reviews, and commercial contract negotiations while maintaining an auditable paper trail.",
  },
  {
    icon: ClipboardList,
    title: "Indian Enterprises, MSMEs & Startups",
    text: "Understand complex vendor MSAs, founder agreements, and non-disclosure terms without waiting weeks for preliminary legal triage.",
  },
]

const doesList = [
  "Segments agreements into numbered clauses and extracts obligations automatically.",
  "Audits covenants against the Indian Contract Act 1872, Arbitration Act 1996 & DPDP Act 2023.",
  "Assigns severity scores, statutory reasoning, and suggested counter-drafts.",
  "Provides a direct workflow to connect with verified Indian legal counsel.",
]

const doesNotList = [
  "Replace the professional representation and judgment of an enrolled Advocate.",
  "Provide legal advice or create a formal lawyer-client relationship under the Advocates Act, 1961.",
  "Guarantee that every specialized state-level stamp duty or local municipal nuance is flagged.",
  "Transmit your confidential agreements outside sovereign Indian data boundaries.",
]

const trustBadges = [
  { icon: Scale, label: "Indian Contract Act, 1872" },
  { icon: Gavel, label: "Arbitration Act, 1996" },
  { icon: ShieldCheck, label: "DPDP Act, 2023 Compliant" },
  { icon: Lock, label: "Sovereign India Data Residency" },
]

export function HomePage() {
  const { user, status } = useAuth()
  const authenticated = status === "authenticated" && user !== null
  const primaryHref = authenticated ? dashboardPathForRole(user.role) : "/signup"

  return (
    <div className="flex flex-col bg-background text-foreground">
      {/* Indian Legal Hero Section - Professional Warm Parchment & Beige */}
      <section className="bg-hero relative isolate overflow-hidden border-b border-[#C5A059]/25 pt-14 pb-16 sm:pt-20 sm:pb-24">
        <div className="mx-auto flex w-full max-w-6xl flex-col items-center px-4 text-center sm:px-6">
          {/* Top Indian Judicial Emblem Badge with Authentic Golden Ashoka Emblem */}
          <div className="animate-rise inline-flex items-center gap-2.5 rounded-full border border-[#C5A059]/40 bg-[#C5A059]/15 px-4 py-1.5 text-xs font-semibold text-[#7A1926] dark:text-[#D4AF37] shadow-xs">
            <img
              src="/images/emblem-ashoka-transparent.png"
              alt="State Emblem of India"
              className="size-4.5 object-contain"
            />
            <span className="tracking-wider uppercase font-legal-title">
              SATYAMEVA JAYATE · BHARATIYA CONTRACT INTELLIGENCE
            </span>
          </div>

          {/* Headline with Cinzel Typography */}
          <h1
            className="animate-rise font-legal-title text-balance mt-6 max-w-4xl text-3xl sm:text-5xl lg:text-6xl font-extrabold tracking-tight text-[#1A1416] dark:text-foreground leading-[1.18]"
            style={{ animationDelay: "60ms" }}
          >
            Contract Risk Auditing,{" "}
            <span className="bg-gradient-to-r from-[#7A1926] via-[#A82B3C] to-[#7A1926] dark:from-[#FAF2E1] dark:via-[#E8CF96] dark:to-[#C5A059] bg-clip-text text-transparent">
              Engineered for Indian Law.
            </span>
          </h1>

          {/* Subtitle */}
          <p
            className="animate-rise mt-6 max-w-2xl text-base sm:text-lg text-[#4E4346] dark:text-muted-foreground leading-relaxed font-sans"
            style={{ animationDelay: "140ms" }}
          >
            JurisScan-AI decomposes dense legal documents into structured clauses, flags unenforceable
            provisions under the <strong className="text-[#1A1416] dark:text-foreground">Indian Contract Act 1872</strong>, and detects arbitration traps with explainable, rule-backed precision.
          </p>

          {/* Action CTAs */}
          <div
            className="animate-rise mt-8 flex flex-wrap items-center justify-center gap-3.5"
            style={{ animationDelay: "220ms" }}
          >
            <Button asChild size="lg" className="btn-gold-primary h-11 px-7 text-sm font-semibold">
              <Link to={primaryHref}>
                {authenticated ? "Open Law Workspace" : "Start Contract Review"}
                <ArrowRight className="ml-2 size-4" />
              </Link>
            </Button>
            <Button asChild variant="outline" size="lg" className="btn-dark-secondary h-11 px-6 text-sm font-medium">
              <Link to="/find-lawyer">
                <Search className="mr-2 size-4 text-[#7A1926] dark:text-[#C5A059]" />
                Find Empanelled Advocate
              </Link>
            </Button>
          </div>

          {/* Indian Legal Trust Bar */}
          <div
            className="animate-rise mt-10 grid grid-cols-2 gap-3 sm:grid-cols-4 w-full max-w-4xl"
            style={{ animationDelay: "340ms" }}
          >
            {trustBadges.map((badge) => (
              <div
                key={badge.label}
                className="flex items-center justify-center gap-2 rounded-lg border border-[#C5A059]/30 bg-white dark:bg-card/50 px-3 py-2 text-xs font-semibold text-[#2E2426] dark:text-muted-foreground shadow-xs"
              >
                <badge.icon className="size-3.5 text-[#7A1926] dark:text-[#C5A059] shrink-0" />
                <span className="truncate">{badge.label}</span>
              </div>
            ))}
          </div>

          {/* Institutional Statutory Authority Strip - 3 Clean Executive Pillars */}
          <div
            className="animate-rise mt-10 w-full max-w-5xl grid grid-cols-1 md:grid-cols-3 gap-4 text-left"
            style={{ animationDelay: "370ms" }}
          >
            {/* Pillar 1: Constitutional Foundation */}
            <div className="flex items-center gap-3.5 rounded-xl border border-[#C5A059]/30 bg-white dark:bg-card p-3.5 shadow-xs hover:border-[#7A1926] transition-all">
              <img
                src="/images/emblem-ashoka-gold.jpg"
                alt="State Emblem of India"
                className="size-13 rounded-lg object-cover border border-[#C5A059]/40 shrink-0 shadow-xs"
              />
              <div className="min-w-0 flex-1">
                <span className="font-legal-title text-xs font-bold text-[#7A1926] block truncate">
                  CONSTITUTIONAL VALIDITY
                </span>
                <p className="text-[11px] text-[#524648] dark:text-muted-foreground leading-tight mt-0.5">
                  Audits commercial liberties under Article 19(1)(g) and public policy thresholds.
                </p>
              </div>
            </div>

            {/* Pillar 2: Due Process & Equity */}
            <div className="flex items-center gap-3.5 rounded-xl border border-[#C5A059]/30 bg-white dark:bg-card p-3.5 shadow-xs hover:border-[#7A1926] transition-all">
              <img
                src="/images/lady-justice-engraving.jpg"
                alt="Lady Justice"
                className="size-13 rounded-lg object-cover border border-[#C5A059]/40 shrink-0 shadow-xs"
              />
              <div className="min-w-0 flex-1">
                <span className="font-legal-title text-xs font-bold text-[#7A1926] block truncate">
                  INDIAN CONTRACT ACT 1872
                </span>
                <p className="text-[11px] text-[#524648] dark:text-muted-foreground leading-tight mt-0.5">
                  Flags void non-competes (Sec 27) and unliquidated penalty traps (Sec 74).
                </p>
              </div>
            </div>

            {/* Pillar 3: Adjudication & Precedents */}
            <div className="flex items-center gap-3.5 rounded-xl border border-[#C5A059]/30 bg-white dark:bg-card p-3.5 shadow-xs hover:border-[#7A1926] transition-all">
              <img
                src="/images/gavel-open-treatise.jpg"
                alt="Judicial Gavel & Treatise"
                className="size-13 rounded-lg object-cover border border-[#C5A059]/40 shrink-0 shadow-xs"
              />
              <div className="min-w-0 flex-1">
                <span className="font-legal-title text-xs font-bold text-[#7A1926] block truncate">
                  ARBITRATION ACT 1996
                </span>
                <p className="text-[11px] text-[#524648] dark:text-muted-foreground leading-tight mt-0.5">
                  Vets tribunal neutrality under Section 12(5) (Perkins Eastman) and seat vs venue.
                </p>
              </div>
            </div>
          </div>

          {/* High-Fidelity Indian Contract Review Workspace Mockup */}
          <div
            className="animate-rise mt-10 w-full max-w-5xl rounded-2xl border border-[#C5A059]/35 bg-white dark:bg-card/95 shadow-xl overflow-hidden text-left"
            style={{ animationDelay: "420ms" }}
          >
            {/* Window Header */}
            <div className="flex items-center justify-between border-b border-[#C5A059]/20 bg-[#F5EFEB] dark:bg-muted/50 px-4 py-3 sm:px-6">
              <div className="flex items-center gap-2">
                <span className="size-3 rounded-full bg-rose-600 inline-block" />
                <span className="size-3 rounded-full bg-amber-500 inline-block" />
                <span className="size-3 rounded-full bg-emerald-600 inline-block" />
                <span className="ml-3 font-mono text-xs text-[#4E4346] dark:text-muted-foreground hidden sm:inline">
                  Commercial_Master_Services_Agreement_India_2026.pdf
                </span>
              </div>
              <div className="flex items-center gap-2">
                <span className="inline-flex items-center gap-1.5 rounded-full bg-red-100 text-red-800 dark:bg-red-500/10 dark:text-red-400 px-2.5 py-0.5 text-[11px] font-semibold border border-red-300 dark:border-red-500/25">
                  <AlertTriangle className="size-3 text-red-600" />
                  Section 27 Void Covenant Flagged
                </span>
                <span className="rounded bg-[#C5A059]/20 px-2 py-0.5 text-[11px] font-bold text-[#6D4F13] dark:text-[#D4AF37] border border-[#C5A059]/35 hidden sm:inline">
                  New Delhi Jurisdiction
                </span>
              </div>
            </div>

            {/* Split Screen Workspace */}
            <div className="grid grid-cols-1 lg:grid-cols-12 min-h-[420px]">
              {/* Left Column: Indian Contract Document View */}
              <div className="lg:col-span-7 border-b lg:border-b-0 lg:border-r border-[#C5A059]/20 p-5 sm:p-6 bg-white dark:bg-background/60">
                <div className="flex items-center justify-between pb-3 border-b border-[#C5A059]/15 text-xs text-[#5C4F52] dark:text-muted-foreground">
                  <span className="font-semibold text-[#1A1416] dark:text-foreground font-legal-title">Contract Audit Stream</span>
                  <span>Governing Law: Republic of India</span>
                </div>

                <div className="mt-4 space-y-4 text-xs font-mono">
                  {/* Flagged Clause 1: Section 27 Restraint of Trade */}
                  <div className="rounded-lg border border-red-300 bg-red-50/70 dark:bg-red-500/8 dark:border-red-500/35 p-3.5 leading-relaxed">
                    <div className="flex items-center justify-between mb-1.5">
                      <span className="font-sans font-bold text-red-700 dark:text-red-400 text-xs flex items-center gap-1.5">
                        <ShieldAlert className="size-3.5" />
                        Clause 17.2 · Post-Termination Non-Compete [VOID UNDER INDIAN LAW]
                      </span>
                      <span className="text-[10px] text-muted-foreground font-sans">Confidence: 99.8%</span>
                    </div>
                    <p className="text-[#261E20] dark:text-foreground/90 font-sans text-xs leading-normal">
                      &quot;The Service Provider agrees that for a period of 24 months post termination, it shall
                      not directly or indirectly solicit, contract with, or provide competing services to any
                      enterprise in the territory of India.&quot;
                    </p>
                    <div className="mt-2 text-[11px] font-sans text-red-900 bg-red-100/90 dark:bg-red-950/40 dark:text-red-300 px-2.5 py-1.5 rounded border border-red-300/80 dark:border-red-500/20">
                      <strong>Statutory Bar:</strong> Void <em>ab initio</em> under <strong>Section 27, Indian Contract Act, 1872</strong> (Restraint of lawful profession/trade). Cannot be enforced even if agreed to mutually.
                    </div>
                  </div>

                  {/* Flagged Clause 2: Perkins Eastman Arbitration issue */}
                  <div className="rounded-lg border border-amber-300 bg-amber-50/70 dark:bg-amber-500/8 dark:border-amber-500/35 p-3.5 leading-relaxed">
                    <div className="flex items-center justify-between mb-1.5">
                      <span className="font-sans font-bold text-amber-800 dark:text-amber-400 text-xs flex items-center gap-1.5">
                        <Gavel className="size-3.5" />
                        Clause 22.4 · Unilateral Sole Arbitrator [INVALID APPOINTMENT]
                      </span>
                      <span className="text-[10px] text-muted-foreground font-sans">Confidence: 98.4%</span>
                    </div>
                    <p className="text-[#261E20] dark:text-foreground/90 font-sans text-xs leading-normal">
                      &quot;In the event of any dispute, the matter shall be referred to a Sole Arbitrator nominated
                      exclusively by the Managing Director of the Customer, whose decision shall be final.&quot;
                    </p>
                    <div className="mt-2 text-[11px] font-sans text-amber-900 bg-amber-100/90 dark:bg-amber-950/40 dark:text-amber-300 px-2.5 py-1.5 rounded border border-amber-300/80 dark:border-amber-500/20">
                      <strong>Supreme Court Precedent:</strong> Ineligible under <strong>Section 12(5) of Arbitration &amp; Conciliation Act, 1996</strong> (<em>Perkins Eastman Architects DPC v. HSCC</em>).
                    </div>
                  </div>

                  {/* Compliant Clause: Stamp Duty & Jurisdiction */}
                  <div className="rounded-lg border border-[#C5A059]/30 bg-[#FAF7F2] dark:bg-card/60 p-3 leading-relaxed">
                    <div className="flex items-center justify-between mb-1">
                      <span className="font-sans font-medium text-[#1A1416] dark:text-foreground text-xs flex items-center gap-1.5">
                        <CheckCircle2 className="size-3.5 text-emerald-600" />
                        Clause 26.1 · Stamp Duty &amp; Courts Jurisdiction [COMPLIANT]
                      </span>
                    </div>
                    <p className="text-[#554A4D] dark:text-muted-foreground font-sans text-xs">
                      &quot;Subject to arbitration, courts at New Delhi shall have exclusive jurisdiction. Duly stamped in accordance with Delhi Stamp Act.&quot;
                    </p>
                  </div>
                </div>
              </div>

              {/* Right Column: Live Statutory Risk Intelligence Feed */}
              <div className="lg:col-span-5 p-5 sm:p-6 bg-[#FAF7F2] dark:bg-card/40 flex flex-col justify-between">
                <div>
                  <div className="flex items-center justify-between pb-3 border-b border-[#C5A059]/20 text-xs">
                    <span className="font-semibold text-[#1A1416] dark:text-foreground font-legal-title">Nyaya Risk Audit</span>
                    <span className="text-xs font-mono font-bold text-[#7A1926] dark:text-[#C5A059]">ICA-1872 v2.4</span>
                  </div>

                  <div className="mt-4 space-y-3.5">
                    <div className="rounded-lg border border-[#C5A059]/30 bg-white dark:bg-card p-3.5 shadow-sm">
                      <div className="flex items-center gap-2">
                        <span className="flex size-5 items-center justify-center rounded-full bg-red-100 dark:bg-red-500/10 text-red-600">
                          <ShieldAlert className="size-3.5" />
                        </span>
                        <span className="text-xs font-bold text-[#1A1416] dark:text-foreground">Critical Statutory Breach</span>
                      </div>
                      <p className="mt-2 text-xs text-[#524648] dark:text-muted-foreground leading-relaxed">
                        Clause 17.2 exposes your firm to non-enforceability risks under Section 27. Indian courts
                        consistently strike down post-employment non-compete covenants.
                      </p>
                      <div className="mt-3 rounded bg-[#FAF2E1] dark:bg-[#C5A059]/10 p-2.5 text-[11px] text-[#5C4314] dark:text-[#E8CF96] border border-[#C5A059]/35">
                        <span className="font-bold text-[#7A1926] dark:text-[#D4AF37]">Recommended Redline:</span> Substitute with narrow non-disclosure of proprietary trade secrets (Sec 27 exception).
                      </div>
                    </div>

                    <div className="rounded-lg border border-[#C5A059]/25 bg-white/80 dark:bg-card/60 p-3.5">
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-semibold text-[#4E4346] dark:text-muted-foreground">Contract Enforceability Index</span>
                        <span className="font-bold text-amber-600 dark:text-amber-400">72 / 100</span>
                      </div>
                      <div className="mt-2 h-2 w-full rounded-full bg-[#E8E2D8] dark:bg-muted overflow-hidden">
                        <div className="h-full bg-gradient-to-r from-red-600 via-amber-500 to-[#7A1926] w-[72%]" />
                      </div>
                      <div className="mt-2 flex items-center justify-between text-[10px] text-[#6E6164] dark:text-muted-foreground">
                        <span>2 Void Covenants</span>
                        <span>1 Arbitral Conflict</span>
                      </div>
                    </div>
                  </div>
                </div>

                <div className="mt-4 pt-3 border-t border-[#C5A059]/20 flex items-center justify-between">
                  <span className="text-xs text-[#6E6164] dark:text-muted-foreground font-mono">Case Docket: #ICA-2026-IND</span>
                  <Link to="/find-lawyer" className="text-xs text-[#7A1926] dark:text-[#C5A059] font-bold hover:underline flex items-center gap-1">
                    Escalate to Advocate →
                  </Link>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Indian Legal KPI Strip - Beige Warm Bar */}
      <section className="border-b border-[#C5A059]/25 bg-[#F5EFEB] dark:bg-card/50 py-10">
        <div className="mx-auto grid max-w-6xl grid-cols-2 gap-6 px-4 sm:px-6 lg:grid-cols-4">
          {metrics.map((metric) => (
            <div key={metric.label} className="flex flex-col gap-1 border-l-2 border-[#7A1926] dark:border-[#C5A059] pl-4">
              <span className="font-legal-title text-3xl sm:text-4xl font-extrabold tracking-tight text-[#7A1926] dark:text-[#D4AF37]">
                {metric.value}
              </span>
              <span className="text-sm font-bold text-[#1A1416] dark:text-foreground">{metric.label}</span>
              <span className="text-xs text-[#524648] dark:text-muted-foreground leading-normal">{metric.desc}</span>
            </div>
          ))}
        </div>
      </section>

      {/* Core Practice Capabilities Grid with Authentic Indian Legal Imagery */}
      <section id="features" className="py-20 sm:py-24 border-b border-[#C5A059]/25 bg-background">
        <div className="mx-auto w-full max-w-6xl px-4 sm:px-6">
          <div className="max-w-2xl">
            <span className="text-xs font-bold tracking-widest text-[#7A1926] dark:text-[#C5A059] uppercase font-legal-title">
              PRACTICE CAPABILITIES
            </span>
            <h2 className="font-legal-title mt-3 text-3xl font-bold tracking-tight text-[#1A1416] dark:text-foreground sm:text-4xl">
              Precision Auditing for the Indian Corporate Ecosystem
            </h2>
            <p className="mt-4 text-[#524648] dark:text-muted-foreground leading-relaxed">
              JurisScan-AI combines legal rule engines with statutory knowledge bases, ensuring contracts
              stand firm before Indian judicial benches, arbitral tribunals, and regulatory bodies.
            </p>
          </div>

          <div className="mt-12 grid gap-6 sm:grid-cols-2">
            {features.map((feature) => (
              <Card
                key={feature.title}
                className="surface-panel rounded-xl border border-[#C5A059]/25 hover:border-[#7A1926] dark:hover:border-[#C5A059]/60 transition-all hover:shadow-md overflow-hidden bg-white dark:bg-card"
              >
                <div className="flex flex-col sm:flex-row items-stretch">
                  <div className="sm:w-36 h-36 sm:h-auto shrink-0 relative overflow-hidden border-b sm:border-b-0 sm:border-r border-[#C5A059]/20 bg-[#FAF7F2]">
                    <img
                      src={feature.image}
                      alt={feature.title}
                      className="w-full h-full object-cover transition-transform duration-300 hover:scale-105"
                    />
                  </div>
                  <CardHeader className="flex-1 p-5">
                    <div className="flex items-center justify-between">
                      <span className="flex size-8 items-center justify-center rounded-lg bg-[#FAF0E1] dark:bg-[#C5A059]/15 text-[#7A1926] dark:text-[#D4AF37] border border-[#C5A059]/35">
                        <feature.icon className="size-4" aria-hidden="true" />
                      </span>
                      <span className="font-legal-title text-[11px] font-bold text-[#7A1926] dark:text-[#C5A059] px-2 py-0.5 rounded border border-[#C5A059]/30 bg-[#FAF4E8]">
                        ARTICLE {feature.num}
                      </span>
                    </div>
                    <CardTitle className="font-legal-title mt-3 text-base text-[#1A1416] dark:text-foreground font-semibold leading-snug">
                      {feature.title}
                    </CardTitle>
                    <CardDescription className="text-xs text-[#524648] dark:text-muted-foreground leading-relaxed mt-1.5">
                      {feature.description}
                    </CardDescription>
                  </CardHeader>
                </div>
              </Card>
            ))}
          </div>
        </div>
      </section>

      {/* Lawyer Discovery & Empanelled Advocate Callout with Authentic Imagery */}
      <section className="border-b border-[#C5A059]/30 py-16 bg-[#F6EFE3] dark:bg-[#C5A059]/5">
        <div className="mx-auto flex w-full max-w-6xl flex-col sm:flex-row items-center justify-between gap-8 px-4 sm:px-6">
          <div className="max-w-xl text-left">
            <div className="inline-flex items-center gap-1.5 rounded-full border border-[#C5A059]/40 bg-[#C5A059]/15 px-3 py-0.5 text-xs font-semibold text-[#7A1926] mb-3">
              <img src="/images/emblem-ashoka-transparent.png" alt="Emblem" className="size-3.5 object-contain" />
              <span>BAR COUNCIL OF INDIA (BCI) COMPLIANT ESCALATION</span>
            </div>
            <h3 className="font-legal-title text-2xl font-bold text-[#1A1416] dark:text-foreground">
              Connect with Specialized High Court &amp; Corporate Advocates
            </h3>
            <p className="mt-2 text-sm text-[#524648] dark:text-muted-foreground leading-relaxed">
              Have a contested agreement or high-stakes dispute? Escalate directly to verified advocates
              specializing in commercial arbitration, corporate diligence, and intellectual property.
            </p>
            <div className="mt-5">
              <Button asChild size="lg" className="btn-brass-gold h-11 px-6 text-sm">
                <Link to="/find-lawyer">
                  <Search className="mr-2 size-4 text-[#1A1308]" />
                  Browse Advocate Directory
                </Link>
              </Button>
            </div>
          </div>

          {/* Right Visual Chamber Badge */}
          <div className="flex items-center gap-3.5 shrink-0">
            <div className="rounded-xl border border-[#C5A059]/40 bg-white p-2 shadow-sm text-center">
              <img
                src="/images/ashoka-pillar-sky.jpg"
                alt="Ashoka Pillar at Sunset"
                className="h-32 w-24 object-cover rounded-lg border border-[#C5A059]/30"
              />
              <span className="font-legal-title text-[10px] font-bold text-[#7A1926] uppercase mt-1 block">
                SUPREME COURT
              </span>
            </div>
            <div className="rounded-xl border border-[#C5A059]/40 bg-white p-2 shadow-sm text-center">
              <img
                src="/images/scales-legal-books.jpg"
                alt="Scales and Law Books"
                className="h-32 w-24 object-cover rounded-lg border border-[#C5A059]/30"
              />
              <span className="font-legal-title text-[10px] font-bold text-[#7A1926] uppercase mt-1 block">
                DILIGENCE
              </span>
            </div>
          </div>
        </div>
      </section>

      {/* Workflow Section */}
      <section id="how-it-works" className="border-b border-[#C5A059]/25 py-20 sm:py-24 bg-background">
        <div className="mx-auto w-full max-w-6xl px-4 sm:px-6">
          <div className="max-w-2xl">
            <span className="text-xs font-bold tracking-widest text-[#7A1926] dark:text-[#C5A059] uppercase font-legal-title">
              LEGAL WORKFLOW
            </span>
            <h2 className="font-legal-title mt-3 text-3xl font-bold tracking-tight text-[#1A1416] dark:text-foreground sm:text-4xl">
              Three-Step Contract Diligence
            </h2>
            <p className="mt-4 text-[#524648] dark:text-muted-foreground leading-relaxed">
              From contract intake to statutory review and lawyer collaboration.
            </p>
          </div>

          <div className="mt-12 grid gap-6 sm:grid-cols-3">
            {steps.map((step) => (
              <Card key={step.title} className="surface-panel rounded-xl border border-[#C5A059]/25 bg-white dark:bg-card">
                <CardHeader>
                  <div className="flex items-center gap-3">
                    <span className="flex size-9 items-center justify-center rounded-lg bg-gradient-to-br from-[#7E1A27] to-[#54121A] text-xs font-bold text-[#FAF2E1] border border-[#C5A059]/40 shadow-sm">
                      {step.num}
                    </span>
                    <step.icon className="size-5 text-[#7A1926] dark:text-[#C5A059]" aria-hidden="true" />
                  </div>
                  <CardTitle className="font-legal-title mt-4 text-base text-[#1A1416] dark:text-foreground font-semibold">
                    {step.title}
                  </CardTitle>
                  <CardDescription className="text-sm text-[#524648] dark:text-muted-foreground leading-relaxed">
                    {step.text}
                  </CardDescription>
                </CardHeader>
              </Card>
            ))}
          </div>
        </div>
      </section>

      {/* Statutory Scope & Governance */}
      <section className="border-b border-[#C5A059]/25 py-20 sm:py-24 bg-[#F8F4EC] dark:bg-card/20">
        <div className="mx-auto w-full max-w-6xl px-4 sm:px-6">
          <div className="max-w-2xl">
            <span className="text-xs font-bold tracking-widest text-[#7A1926] dark:text-[#C5A059] uppercase font-legal-title">
              STATUTORY GOVERNANCE
            </span>
            <h2 className="font-legal-title mt-3 text-3xl font-bold tracking-tight text-[#1A1416] dark:text-foreground sm:text-4xl">
              Institutional Transparency &amp; Practice Boundaries
            </h2>
            <p className="mt-4 text-[#524648] dark:text-muted-foreground leading-relaxed">
              JurisScan-AI operates as an advanced document intelligence tool under Bar Council of India (BCI) norms.
            </p>
          </div>

          <div className="mt-12 grid gap-6 lg:grid-cols-2">
            <Card className="surface-panel rounded-xl border border-[#C5A059]/25 bg-white dark:bg-card">
              <CardHeader className="pb-3 border-b border-[#C5A059]/20 flex flex-row items-center justify-between">
                <CardTitle className="font-legal-title text-base text-[#1A1416] dark:text-foreground font-semibold flex items-center gap-2">
                  <CheckCircle2 className="size-4.5 text-emerald-600" />
                  Platform Capabilities
                </CardTitle>
                <img
                  src="/images/emblem-official-seal.jpg"
                  alt="Official Seal"
                  className="size-7 rounded object-cover border border-[#C5A059]/40"
                />
              </CardHeader>
              <ul className="flex flex-col gap-3 p-5">
                {doesList.map((item) => (
                  <li key={item} className="flex items-start gap-3 text-sm text-[#524648] dark:text-muted-foreground">
                    <ShieldCheck className="mt-0.5 size-4 shrink-0 text-emerald-600" aria-hidden="true" />
                    <span>{item}</span>
                  </li>
                ))}
              </ul>
            </Card>

            <Card className="surface-panel rounded-xl border border-[#C5A059]/25 bg-white dark:bg-card">
              <CardHeader className="pb-3 border-b border-[#C5A059]/20 flex flex-row items-center justify-between">
                <CardTitle className="font-legal-title text-base text-[#1A1416] dark:text-foreground font-semibold flex items-center gap-2">
                  <BookOpen className="size-4.5 text-[#7A1926] dark:text-[#C5A059]" />
                  Practice &amp; Regulatory Boundaries
                </CardTitle>
                <img
                  src="/images/ashoka-statue-fabric.jpg"
                  alt="Ashoka Statue"
                  className="size-7 rounded object-cover border border-[#C5A059]/40"
                />
              </CardHeader>
              <ul className="flex flex-col gap-3 p-5">
                {doesNotList.map((item) => (
                  <li key={item} className="flex items-start gap-3 text-sm text-[#524648] dark:text-muted-foreground">
                    <FileText className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                    <span>{item}</span>
                  </li>
                ))}
              </ul>
            </Card>
          </div>
        </div>
      </section>

      {/* Role-Based Workspaces */}
      <section className="border-b border-[#C5A059]/25 py-20 sm:py-24 bg-background">
        <div className="mx-auto w-full max-w-6xl px-4 sm:px-6">
          <div className="max-w-2xl">
            <span className="text-xs font-bold tracking-widest text-[#7A1926] dark:text-[#C5A059] uppercase font-legal-title">
              ROLE WORKSPACES
            </span>
            <h2 className="font-legal-title mt-3 text-3xl font-bold tracking-tight text-[#1A1416] dark:text-foreground sm:text-4xl">
              Configured for Every Legal Stakeholder
            </h2>
            <p className="mt-4 text-[#524648] dark:text-muted-foreground leading-relaxed">
              Dedicated interfaces designed specifically for advocates, corporate teams, and individual clients.
            </p>
          </div>

          <div className="mt-12 grid gap-6 sm:grid-cols-3">
            {audiences.map((audience) => (
              <Card key={audience.title} className="surface-panel rounded-xl border border-[#C5A059]/25 bg-white dark:bg-card">
                <CardHeader>
                  <span className="flex size-10 items-center justify-center rounded-lg bg-[#FAF0E1] dark:bg-[#C5A059]/15 text-[#7A1926] dark:text-[#D4AF37] border border-[#C5A059]/30">
                    <audience.icon className="size-5" aria-hidden="true" />
                  </span>
                  <CardTitle className="font-legal-title mt-4 text-base text-[#1A1416] dark:text-foreground font-semibold">
                    {audience.title}
                  </CardTitle>
                  <CardDescription className="text-sm text-[#524648] dark:text-muted-foreground leading-relaxed">
                    {audience.text}
                  </CardDescription>
                </CardHeader>
              </Card>
            ))}
          </div>
        </div>
      </section>

      {/* Enterprise Bottom Banner - Warm Indian Courtroom Footer Accent */}
      <section className="relative overflow-hidden border-b border-[#C5A059]/25 bg-hero py-20 sm:py-24">
        <div className="relative z-10 mx-auto flex w-full max-w-6xl flex-col items-center text-center gap-6 px-4 sm:px-6">
          <div className="inline-flex items-center gap-2 rounded-full border border-[#C5A059]/40 bg-[#C5A059]/15 px-3 py-1 text-xs font-semibold text-[#7A1926]">
            <img src="/images/emblem-ashoka-transparent.png" alt="Emblem" className="size-3.5 object-contain" />
            <span className="uppercase tracking-widest font-legal-title">EMPOWER YOUR LEGAL PRACTICE</span>
          </div>
          <h2 className="font-legal-title text-balance max-w-2xl text-3xl sm:text-4xl font-bold tracking-tight text-[#1A1416] dark:text-foreground">
            Begin Your Indian Contract Diligence Today
          </h2>
          <p className="max-w-xl text-[#524648] dark:text-muted-foreground leading-relaxed">
            Eliminate hours of manual contract vetting. Upload an agreement and inspect explainable,
            statute-backed findings in under 30 seconds.
          </p>
          <div className="mt-2 flex flex-wrap items-center justify-center gap-3.5">
            <Button asChild size="lg" className="btn-gold-primary h-11 px-8 text-sm font-semibold">
              <Link to={primaryHref}>
                {authenticated ? "Open Law Workspace" : "Get Started Now"}
                <ArrowRight className="ml-2 size-4" />
              </Link>
            </Button>
            <Button asChild variant="outline" size="lg" className="btn-dark-secondary h-11 px-6 text-sm font-medium">
              <Link to="/find-lawyer">
                <Search className="mr-2 size-4 text-[#7A1926] dark:text-[#C5A059]" />
                Consult an Advocate
              </Link>
            </Button>
          </div>
        </div>
      </section>
    </div>
  )
}
