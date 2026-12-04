# JurisScan-AI annotation guidelines v0.2

For annotators labelling contract clauses in the v0.2 schema
([`DATASET_SCHEMA_v0.2.md`](DATASET_SCHEMA_v0.2.md)). Records written under
these rules use `"guideline_version": "0.2"`. The category and risk definitions
carry over from the pilot design ([`DESIGN.md`](DESIGN.md) sections 2–3), with
the process rules below added.

## 1. Unit, source and privacy

1.1 **One clause per record.** A clause is one numbered provision or
sub-provision as segmented by the JurisScan pipeline. Do not merge or split
clauses to make labelling easier; flag bad segmentation in `notes` instead.

1.2 **Copy text exactly.** Keep typos and OCR errors. The model must learn to
handle real extracted text. Set `text_origin` to `OCR` for scanned pages.

1.3 **Source documents.** Give every contract one pseudonymous
`source_document_id` (for example `DOC-2026-0001`) and use it for all of its
clauses. Never put a party name, file name or case number in an id.

1.4 **Personal data.** Replace names of natural persons, addresses, phone
numbers, e-mail addresses and account numbers in `clause_text` with
placeholders (`[PERSON]`, `[ADDRESS]`, ...) before annotation. Annotator ids
are pseudonyms (`ann-01`), never e-mail addresses; the validator rejects `@`.

1.5 **Allowed sources.** Use only contracts you are permitted to use for model
training. Record public templates as `PUBLIC_TEMPLATE`. AI-generated text
(`SYNTHETIC_AI`) never enters the gold test set.

## 2. Clause category (one of 25)

2.1 **Primary-category rule.** Label the clause's *operative* obligation or
right, not words it merely mentions.

| Category | Use for |
|---|---|
| TERMINATION | Right to end the agreement, grounds, consequences of ending |
| NOTICE_PERIOD | Length of notice and how notice is given (when that, not termination, is the point) |
| PAYMENT_AND_FEES | Amounts, schedule, taxes, fee changes |
| PAYMENT_DEFAULT_AND_LATE_FEES | Consequences of non-payment (interest, suspension, late fees) |
| PENALTIES_AND_LIQUIDATED_DAMAGES | Pre-agreed sums for breaches other than non-payment |
| LIABILITY | Caps, exclusions, allocation of loss |
| INDEMNIFICATION | Duty to reimburse or defend against third-party or specified loss |
| CONFIDENTIALITY | Non-disclosure of business information |
| DATA_PRIVACY | Handling, retention and sharing of personal data |
| CONSENT_AND_AUTHORIZATION | The consent mechanism itself (scope, form, withdrawal) |
| INTELLECTUAL_PROPERTY | Ownership, licences, assignment of IP |
| DISPUTE_RESOLUTION | Escalation, complaint windows, non-arbitral deciders |
| ARBITRATION | Arbitration agreement, seat, appointment, costs |
| JURISDICTION_AND_GOVERNING_LAW | Governing law, court forum |
| RENEWAL_AND_AUTO_RENEWAL | Renewal terms and automatic renewal |
| WARRANTIES_AND_REPRESENTATIONS | Statements of fact and promises about quality or status |
| SERVICE_LEVELS_AND_DELIVERABLES | Uptime, acceptance, response times, deliverables |
| NON_COMPETE_AND_NON_SOLICITATION | Restraints on competing or soliciting staff/clients |
| FORCE_MAJEURE | Excuse for events outside a party's control |
| ASSIGNMENT_AND_SUBCONTRACTING | Transfer of rights/obligations, subcontracting |
| AUDIT_AND_ACCESS_RIGHTS | Inspection, monitoring, access to premises or systems |
| EMPLOYMENT_AND_COMPENSATION | Duties, pay and benefits of employment |
| RENTAL_AND_TENANCY | Deposit, rent, repairs, entry and other tenancy terms |
| CONSUMER_RIGHTS_AND_REFUNDS | Consumer refunds, cancellations, statutory consumer rights |
| OTHER | Boilerplate (severability, amendment, entire agreement) and anything else |

2.2 **Tie-breaks.** "30 days' notice to terminate" is TERMINATION; a clause
about *how* notices are served is NOTICE_PERIOD. Interest on late payment is
PAYMENT_DEFAULT_AND_LATE_FEES, not PAYMENT_AND_FEES. If two categories are
genuinely equal, choose the one listed first in the table and explain in
`notes`.

2.3 Use OTHER only when no category fits. Do not use it for uncertainty.

## 3. Risk level

3.1 **Perspective.** Rate risk for the `affected_party`: the party that bears
the obligation or loses the protection. Use `BOTH_PARTIES` only for genuinely
mutual clauses.

3.2 **Levels.** Judge from the text provided.

- **LOW**: clear and reasonably balanced, with visible safeguards.
  `risk_type` must be `NONE`.
- **MEDIUM**: a real concern that needs clarification or negotiation (vague
  terms, unilateral but defensible discretion, missing safeguards), not
  clearly severe. This is the default when the text is ambiguous and context
  is missing.
- **HIGH**: substantial exposure on the face of the text, for example uncapped
  or fault-independent liability, forfeiture of earned money, blanket data
  waivers, a unilateral decider, no procedural protection, or sums that look
  disproportionate. HIGH never rests on a single keyword.

3.3 **Mitigators lower the level:** caps, notice, cure periods, carve-outs,
reasonableness standards.

3.4 **HIGH means "priority review", not "illegal".** Commercial disadvantage
is not legal invalidity.

3.5 **Write `risk_reason` first.** If your reason and your level disagree,
change the level.

3.6 **Context.** If the level depends on facts outside the clause (definitions,
schedules, state law), set `context_required: true` and say what is missing in
`notes`.

3.7 **`risk_type`** names the main kind of exposure: `CONTRACTUAL`,
`FINANCIAL`, `LEGAL_COMPLIANCE`, `OPERATIONAL` or `PRIVACY`; `NONE` only for
LOW.

## 4. Legal references

4.1 Leave `legal_reference` null and use `NOT_APPLICABLE` when no provision is
relied on.

4.2 A provision you think applies but have not checked is `NEEDS_REVIEW`.

4.3 Only a legal professional who has checked the current text of the
provision may set `VERIFIED`. Never copy a citation from a model's output as
`VERIFIED`.

## 5. Process: annotation and adjudication

5.1 **Independent labels.** Each annotator labels without seeing the others'
labels, and records them in their own `annotations[]` entry.

5.2 **Double annotation.** Every clause intended for validation or test, and
at least 20% of training clauses, gets two independent human annotations. At
least one annotator on gold clauses must be a `LEGAL_EXPERT`.

5.3 **Outcomes.**
- Both annotators agree on both labels: `AGREED`; the final labels are theirs.
- They disagree on either label: `DISPUTED` until an adjudicator (preferably a
  third `LEGAL_EXPERT` who did not annotate the clause) decides. Then set
  `ADJUDICATED`, `adjudicator_id`, the final labels and a `comment` that
  explains the decision with reference to these guidelines.
- One human annotation only: `SINGLE_ANNOTATED` (training only, never gold).
- Machine-produced labels: `UNREVIEWED` with a `MACHINE` annotation. Never
  promote them by copying them into a human annotation.

5.4 **Agreement monitoring.** After each batch, run the validator and read
the agreement figures (percent agreement and Cohen's kappa per label field).
Low agreement on a category means its definition needs clarifying: update this
guideline, bump `guideline_version`, and re-check affected clauses.

5.5 **Gold test set.** Build and lock it first, from `AGREED` or `ADJUDICATED`
records that are not `SYNTHETIC_AI`, drawn from source documents that will
never be used for training. Do not tune anything on it.

## 6. Checklist before submitting a batch

- [ ] `scripts/validate_dataset.py --data <batch>.jsonl` passes with no errors.
- [ ] No personal data in `clause_text`, ids or comments.
- [ ] Every `DISPUTED` record is listed for adjudication.
- [ ] `risk_reason` explains the level in one or two sentences.
