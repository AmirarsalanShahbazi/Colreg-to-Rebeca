# Rule 23(a) formalization review

The prior accepted Binding and Synthesis run found zero eligible assertions
across 34 extracted statements. In that extraction, the ten obligations and
one prohibition had null operators and values. The planner already understood
explicit Boolean comparisons. A binding to a Boolean field therefore gave
symbol correspondence without giving the planner an executable predicate.

The table refers to the prior extraction IDs. The source input includes
contextual clauses from Rules 3 and 20 and alternatives from Rule 23(d).
The direct dependencies for the ordinary Rule 23(a) lights include underway
status. The day/night rules and replacement alternatives appear separately
in the extraction. A usable Property would need to retain their relationship
to the light obligations rather than broaden those obligations by omission.

| Prior statements | Requirement | Evidence and blocker |
| --- | --- | --- |
| 02–03 | Lighting requirements in all weather and at night | No aggregate compliance or day/night state. Only the nighttime statement carried an extracted time guard. |
| 05 | Prohibition on other lights with its stated exceptions | No classification of exhibited lights as prescribed or other. The model lacks evidence for mistakability, impairment, and look-out effects. |
| 08 | Daytime exhibition of prescribed lights in restricted visibility | The restricted-visibility flag is a candidate model concept. The model lacks day/night and carriage and exhibition of the applicable prescribed set. A single flag cannot encode their conjunction. |
| 14 | Annex I conformity of lights and shapes | The excerpt references Annex I, and the model has no conformity evidence. |
| 16 | Exhibit a forward masthead light | The masthead flag is a candidate correspondence. Actual exhibition and forward placement are unestablished. The underway guard is unresolved. |
| 17–19 | Exhibit a second masthead light abaft and above the first, with the under-50-meter exception | One undifferentiated masthead flag supplies neither the second light nor the placement relation. The exception and underway guard remain applicable. |
| 20 | Exhibit sidelights | The on-state field supplies a candidate display fact. The extraction has no scalar comparison, the underway guard is unresolved, and the alternatives can change the required configuration. |
| 21 | Exhibit a sternlight | The corrected Binding cites the stern-light flag. The evidence leaves carriage versus active exhibition unresolved. Underway and alternative applicability remain unresolved. |
| 29 | Exhibit sidelights if practicable when using the under-seven-meter alternative | The sidelight on-state does not establish use of the replacement, white color, or practicability. The model lacks a validated maximum-speed comparison and physical length scale. |
| 34 | Place and align the combined sidelight lantern when using the displacement permission | The model lacks lantern count, position, alignment, and the fitting-practicability conditions. |

The power-driven category flag supports classification of the modeled ships.
The vessel length field is a candidate scalar antecedent for the 50, 12, and
7 meter thresholds, with units still unverified. The remaining 23 statements
consist of definitions, scopes, conditions, and exceptions. The synthesis
engine cannot treat those as independent obligations. The two unblocked
length comparisons had no eligible dependent obligation. The maximum-speed
condition requires a defined physical maximum in knots. The stored current
speed is initialized from a scaled constructor value, and the copied original
value alone does not establish that maximum.

## Implemented changes

A concept binding can supply a statement-specific Boolean truth value for a
qualitative predicate. Both runners require an exact statement citation, an
exact scalar Boolean declaration citation, and a binding without semantic
limitations. The planner uses the resulting comparison with its existing
guards, comparison renderer, and response validation. It blocks Boolean and
qualitative obligations when extracted exceptions have unresolved
applicability. The current contract records exception clauses but does not
link them reliably to the obligations they alter or encode general replacement
configurations. Keeping them unresolved prevents a generic light flag from
silently overriding Rule 23(d). Binding and Synthesis prompts describe the
contract, including the evidence and applicability requirements.

A stronger model would need evidence-backed underway state derived from
anchoring, shore fastening, and grounding, and a day/night signal for the
lighting scope. Actual display and geometry need independently observable
light-specific state, including a separate second masthead light and its
position. The alternatives need explicit replacement configuration,
practicability, and physical length and maximum-speed evidence. Any such
extension must define how those observations are initialized and updated.
The original model and source input are unchanged.

## Fresh run with model refinement

The Coordinator ran all stages through Synthesis from scratch. Three native
specialist invocations returned accepted responses. COLREG Extraction produced
35 statements, Rebeca Extraction inventoried the original model, and Semantic
Binding accepted seven mappings and left 27 concepts unresolved. It proposed
zero derivations. Synthesis recorded a disposition for every statement, copied
the model byte-for-byte, and generated zero assertions. The diff is empty.
Property compilation and RMC were skipped because there was no supported
Property. Vacuity assessment does not apply to this run.

The Binding contract can now propose evidence-backed Boolean or integer
derivations over fixed actor-local inputs. Synthesis verifies the operands,
preserves guards and exceptions, and produces only the needed declarations and
constructor assignments. Those fields have no runtime writes. The previous
helper-only Synthesis patch interface could not add this state.

Rule 23(a) still needs evidence of legal underway status, day/night
applicability, active exhibition and placement, and Annex I conformity. The
power-driven flag only supports the modeled vessel classification. The
sternlight flag does not distinguish carriage from active exhibition. The
second masthead light, its relative placement, and the applicability of Rule
23(d) alternatives still require model evidence. In particular, maximum speed
in knots, substitute light configuration and color, and fitting and
exhibition practicability cannot be derived from the available fields.

A separate synthetic fixture exercised the refinement changes with the pinned
timing-corrected RMC. Both generated assertions compiled, RMC returned
`satisfied` after three reached states and five transitions, and the exported
state space showed an active guard on `s1`. The derived guard was permanently
false on `s2`. This validates the toolchain and the tested derivation procedure.
See the experiment's execution provenance for fixture paths and timing.
