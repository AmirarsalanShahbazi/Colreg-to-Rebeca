# Shared definitions

`links.json` maps operative input paths relative to `inputs/colreg` to shared
definition IDs. Each ID names a JSON record with a verbatim quotation and
source citation. The Coordinator tracks linked files as extraction inputs and
sends only records with a reviewed decomposition. Text-only records use the
`legalDefinition` schema in [the extraction schema](../../../schemas/colreg-extractor.schema.json).
The same loader exposes them with `include_text_only=True`, subject to each
record's scope. Existing records without a `scope` field are general.

Rule 21 is scoped to Part C and Rule 32 to Part D. Annex I, Section 1 supplies
the technical meaning of height above the hull. Its benchmark link is to
Rule 20(e), which expressly incorporates the provisions of Annex I. An
isolated reference to a different Annex I section does not bring this
definition into scope.

Rule 3 is the General Definitions rule. Its introductory qualification is
“For the purpose of these Rules, except where the context otherwise requires:”
These definitions may apply across Parts. A definition specific to a Part
retains that Part's scope. Rule 1 governs application and Rule 2 governs
responsibility. Neither supplies a definition for this dictionary.

The Rule 3 records preserve the wording of the 2018 consolidated edition,
including the printed punctuation in (a) and the non-exhaustive list in
(g)(i)–(vi). PDF line wraps are joined within each paragraph.

Rule 3(i) uses the wording preserved in the historical `Rule23a.txt` input.
The definition requires all three negative conditions: the vessel is not at
anchor, is not made fast to the shore, and is not aground. The four G1 Rule 23(a)
units directly use the term. G1 Rules 23(b) and 23(c) refer to the lights
prescribed by paragraph (a) and state their own applicability conditions.
The historical `Rule23a.txt` includes Rule 3(i) as archived context. Its bytes
are part of the provenance of the historical experiment and reviewed scenario.

To add a shared definition, add a source record and link the applicable inputs.
Current records support `all` or `any` over Boolean components of one participant.
Each component supplies the truth value required by the definition. Semantic
Binding independently supplies the field value that represents the truth of
each component. Synthesis requires evidence for every component before it can
render the guard from existing fields. Quantitative, relational, and nested
formulas need additional support.
