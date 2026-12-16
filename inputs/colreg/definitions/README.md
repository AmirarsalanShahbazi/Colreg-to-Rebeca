# Shared definitions

`links.json` maps operative input paths relative to `inputs/colreg` to shared
definition IDs. Each ID names a JSON record here with a verbatim quotation, a
source citation, and a reviewed decomposition. The Coordinator sends the
records separately and tracks their files as extraction inputs.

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
