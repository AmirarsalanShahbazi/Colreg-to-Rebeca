# Rule 13(b) evaluation scope

The supplied text contains the in-sight definition, the section applicability
clause, and the initial overtaking classification. It supplies no stand-alone
maneuver duty. The words "shall be deemed" introduce a definition. The give-way
obligation, uncertainty handling, and persistence of overtaking status lie
outside the supplied clause. No property-level TQC score applies without a
generated Property.

## Clause selection and binding

| Clause component | Assessment |
| --- | --- |
| In sight of one another and section applicability | Pairwise visual observability. The reference model has visibility flags, a proximity calculation, and a LIDAR process. These do not establish that one vessel can be observed visually from the other. |
| Coming up with another vessel | Ordered, time-dependent relationship. Positions and velocities are candidate inputs. The model and excerpt supply no verified approach criterion or synchronized pair observation contract. |
| More than 22.5 degrees abaft the beam | An objective geometric component in the modeled grid once the roles are selected. It uses the overtaken vessel's frame and the approaching vessel's relative position. |
| Hypothetical view of only the sternlight at night | Describes the sector from the approaching vessel's viewpoint. It does not restrict the classification to nighttime. The reference light flags and nominal ranges do not provide observer-relative light visibility. |
| Initial overtaking classification | Potentially expressible as an ordered-pair predicate after the prerequisites are supported. The current setup covers individual geometric inputs and the angular component, with the full classifier unresolved. |

The extractor retained an approaching vessel and a distinct counterpart.
Binding identified both `Ship` instances as candidates for each role, without
assigning an encounter-specific pair. The 12 unresolved binding records
represent six statement concepts across two roles, not 12 duties.

## Angle and reference-frame audit

The original model defines heading codes 0 through 7 in 45° counterclockwise
steps from East. The movement deltas confirm that positive x points East and
positive y points North in the grid. `MapServer.getAngleFromDir` converts a
normalized heading code `d` to `45*d` degrees. This is a heading conversion.
It does not calculate the line of sight between vessels.

To audit the angle alone, use an ordered pair A (approaching) and B (being
approached). In the shared grid, form the nonzero vector B→A. Subtract B's
forward heading from that vector's bearing, using the same East/CCW degree
convention, and normalize to [0°, 360°). The condition "more than 22.5 degrees
abaft her beam" then gives the open interval (112.5°, 247.5°). The boundaries
are excluded and directly astern (180°) is included. A coincident position
has an undefined bearing. Swapping A and B changes both the observation
vector and the heading reference.

The analytic check was cross-checked against the model movement vectors on
15 explicit angle cases, including both exact boundaries and wraparound, and
7,680 nonzero grid displacements and heading combinations. The grid check
uses the dot and cross products of B's heading vector and B→A. With positive
rear projection R and absolute transverse projection T, the rear sector is
T < R(1 + sqrt(2)). This is a sector audit and supplies no evidence that the
vessels are coming up, visible, or in an overtaking encounter.

The map's ship array stores independently updated position, heading, and
velocity records. A pair calculation would require an explicit sampling
contract. The copied LIDAR scan loop also reads the third and fourth slots
into velocity and direction in the opposite order from the writer, whereas
the scan's own-ship heading lookup takes the third slot. That discrepancy
is an additional reason to avoid treating this sensor code as an overtaking
observer. This experiment leaves the original model intact.

## Planner behavior

A single regulatory role can be checked independently for several model
actors. Multiple regulatory roles require a validated relation. The planner
now leaves a multi-role predicate and any dependent check unresolved unless
the relationship can be represented. The current scenario template also
rejects a multi-role applicability prerequisite. This prevents using a pair
bearing or sight concept as separate actor-local comparisons. No classifier
implementation or scenario assumption is introduced for this excerpt.

## Observed outcome

All three native specialists ran and the deterministic Rebeca extraction
completed. The run finished partial after Synthesis. Extraction identified
six statements: three definitions, one scope, and two conditions. Binding
mapped the two participant entities and left their relational concepts
unresolved. Synthesis returned six unresolved dispositions, zero assertions,
and a byte-identical model copy with an empty diff.

The excerpt provides useful inputs for a future ordered-pair classifier but
contains zero standalone duties suitable for this invariant pipeline. TQC,
compilation, RMC state and transition counts, and guard reachability are
inapplicable because no Property was produced. The analytic sector checks
are independent of RMC.

The deterministic regression suite passed, including tests that keep unrelated
duties eligible and reject reduced relational scopes in both planners.
Saved Rule 22(a), Rule 23(a), and Rule 19(a,b) Properties and models reproduced
byte-for-byte. Historical manifests are kept with the implementation hashes
of their original runs.
