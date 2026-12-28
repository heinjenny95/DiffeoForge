# Transparent Deformetrica parameter calibration

New automatic desktop pilots use the [v149 guided route](V149_GUIDED_PILOT.md):
template/coverage suggestions, two one-target method trials, visual checkpoints,
targeted parameter changes and a joint check. The broad grids and AFK policies
below remain documentation of legacy/expert studies, not the new default route.

Status: **implemented deterministic planning, broad combined kernel screening,
automatic candidate execution, subject-level and reconstruction-wide QC,
weight-sensitivity and subject-bootstrap robustness gates, optional visual QC,
and one-operation uncertainty-qualified reporting. Full-cohort and external
biological validation remain required before a manuscript claim.**

## Why this workflow exists

There is no universally correct Deformetrica kernel width. Attachment width
defines the surface detail used by the matching term. Deformation width defines
the spatial correlation of motion. Control-point spacing changes model
resolution and computational cost. Noise standard deviation changes the
relative weight of data fit and deformation regularity.

Mesh size and sampling constrain defensible candidates, but they do not reveal
which anatomical features matter to a biological question. DiffeoForge
therefore keeps three sources of information separate:

| Source | What it contributes | What it cannot prove |
| --- | --- | --- |
| Aligned meshes | physical scale, sampling floor, geometric diversity | biological relevance or correspondence quality |
| Researcher intent | feature scale and local/global deformation question | registration success |
| Pilot evidence | residuals, deformation cost, distortion, runtime, optional visual review | generalization until full-cohort confirmation |

## Desktop workflow

1. Confirm existing alignment or complete and approve DiffeoForge landmark GPA.
   With existing alignment, the project imports PLY, OBJ, and STL as VTK copies
   using the supplied surface coordinates and triangle connectivity. The project
   records source and output checksums and binds the pilot to the VTK copies.
2. Choose the surface-detail and deformation-scale research intents.
3. Select **Analyze aligned meshes**. This is read-only.
4. Optionally select **Measure on 3D template** and click the two endpoints of
   the smallest feature that the atlas should preserve. The Euclidean distance
   is stored in the declared coordinate unit.
5. Choose the requested pilot-subject count. Optionally load a CSV with the
   exact columns `filename,stratum,is_extreme`, then build the calibration
   plan. DiffeoForge refuses an undersized pilot rather than silently omitting
   a declared extreme or stratum.
6. Review or export the self-contained methods report.
7. Create the project. The recommendation and calibration-plan fingerprints
   are embedded in `atlas.yaml`.
8. After the automatic Deformetrica setup check passes, open **Automatic
   Deformetrica pilot calibration**.
9. Select **Run complete four-stage pilot** once. DiffeoForge first screens
   attachment and deformation scales together, then refines deformation, noise,
   and time points. The search is logarithmically spaced around the biological
   priorities declared in step 2 and crosses the conservative mesh-sampling
   diagnostic. Already completed candidates are retained if execution is
   continued later.
10. At each stage, DiffeoForge rejects candidates with failed execution,
    missing convergence evidence, invalid atlas or reconstruction faces, or
    incomplete metrics. It computes the Pareto front but does not trust one
    hand-set weighting. The same decision is repeated across predeclared weight
    perturbations, an independent weighted-rank aggregation, and deterministic
    pilot-subject bootstraps. Automatic selection is permitted only after the
    robust gate passes and the preferred attachment, deformation,
    control-spacing, and noise values are interior to their tested ranges. A
    minimum/maximum winner is explicitly reported as `search range not
    bounded`; it requires outward evidence or a recorded provisional researcher
    decision even when its within-grid evidence grade is robust. Otherwise the
    stage is explicitly `sensitive` or `ambiguous` and requires additional
    evidence or a recorded researcher decision.
11. After stage four, read the concise recommended values and open the complete
    HTML report. It explains what every parameter changes, how each stage was
    evaluated, all tested alternatives and scores, limitations, and the required
    full-cohort confirmation. A deterministic JSON version is stored beside it.
12. Optionally enable **Advanced mode** before starting to pause after each
    stage and select every candidate manually. Relative automatic observations
    such as closest surface match, least atlas area change, lowest deformation
    cost, and fastest pilot run then appear as explained color-coded rows.
13. Optionally open **Visual QC** for any candidate when a reconstruction
    comparison would help. Blue wireframes show the exact bound original pilot
    meshes and orange surfaces show their Deformetrica reconstructions in the
    same rotatable camera. A recorded visual pass keeps the candidate eligible;
    a recorded visual failure excludes it. Not performing visual QC does not
    prevent selection.
14. When visual QC is performed, open every required pilot-specimen pair before
    recording a pass or failure. DiffeoForge stores `passed`, `failed`, or
    `not_performed` for every option in the append-only stage provenance.
15. After stage four, switch the main workflow to
    `selected/atlas-calibrated.yaml` and review it before the required
    full-cohort confirmation run.

Changing meshes, template, GPA evidence, units, research intent, feature
measurement, pilot count, manual inclusion, or biological pilot declarations invalidates the
current plan.

## Representative pilot selection

### Direct manual inclusion (v90)

After aligned-mesh analysis, use **Always include these meshes**: choose/search
a target mesh in the dropdown, then **Add**. Select a listed mesh and **Remove**
to undo it. No CSV is needed. Choices are mandatory subjects, not biological
outlier labels. They occupy slots within the pilot total (for example, one
manual subject plus seven automatic subjects in an eight-subject pilot).
The visible total increases when needed for manual choices, up to the existing
20-subject desktop limit. The template is already used separately and is not
listed as a target. Only subjects matching the analyzed input cohort are shown.

Changes invalidate the draft plan. Re-analysis of the same input cohort keeps
the choices; switching cohorts clears them with a visible notice. Optional CSV
strata/extremes are combined without duplicate slots; insufficient capacity for
all requirements produces an explicit error, never silent exclusion. Manual
names are bound into plan fingerprints, reports, canonical VTK conversion and
stored study provenance. Existing plans without manual choices keep their
fingerprints. This selects pilot coverage only; it does not start computation,
change full-cohort membership, approve anatomy or overwrite an existing study.

### Automatic shape coverage

The template is excluded. Newly analyzed cohorts use `aligned-area-shape-v1`:
translation- and uniform-scale-normalized **surface shape**, retaining the
shared anatomical alignment. The descriptor combines exact area-weighted
surface moments, supports in 26 directions, and radial/directional distribution
quantiles from 4,096 deterministic area-uniform samples. Robustly scaled,
equally weighted feature families are used to select:

1. the descriptor medoid;
2. successive farthest-first descriptor extremes.

When **Recommend size from form diversity** is enabled, selection can stop
once all subjects are within the descriptor radius. The automatic budget is
the rounded square root of the cohort size, limited to 4–12 slots and to the
available subjects. Required subjects and declared strata take priority and
can raise that budget. The plan reports any forms outside the radius at the
suggested count. Turn off the recommendation to set the pilot size manually.

Filename ordering resolves exact ties. The same bytes and settings therefore
produce the same selection and fingerprint. Vertex/triangle count and absolute
size no longer drive this selection; sampling scale still informs parameter
planning separately. Canonical triangle ordering removes vertex/face-order
dependence, not all remeshing dependence. Local concavities can contribute even
when bounding boxes match, but a finite descriptor can miss small features.
This is a shape-diversity heuristic, not correspondence, a universal outlier
detector, or anatomical validation. Incorrect orientation can dominate it.
The synthetic regression tests are not a 300-specimen performance or biological
validation claim. Known difficult cases remain useful optional declarations.

Stored legacy plans retain their original selections and fingerprints. Legacy
geometry-only observations keep their historical descriptor; mixing old and
new observations is refused and requires a fresh aligned-mesh analysis.

When sex, species, treatment, locality, known morphology, or another manuscript
factor matters, the optional declaration CSV adds researcher-authored evidence
before selection. Every row names one exact subject and may assign a stratum,
mark the subject as an explicit biological extreme, or both. Selection then:

1. includes manually chosen subjects and every declared extreme;
2. adds a deterministic within-stratum medoid for each stratum not already
   represented by an included extreme;
3. adds the whole-cohort descriptor medoid when space remains; and
4. fills remaining slots by the unchanged farthest-first geometry rule.

The plan, fingerprint, JSON, HTML methods report, and eventual pilot study bind
the normalized declarations and each subject's selection role. Unknown or
duplicate filenames, inconsistent stratum spelling, invalid boolean values,
and a pilot count too small for the declared coverage fail explicitly. A
stratum declaration guarantees pilot inclusion coverage only; it does not
prove biological representativeness or make the labels outcomes for automatic
parameter scoring.

## From atlas QC to bounded recalibration (v89)

For a completed Deformetrica atlas, record and visually inspect an
**Implausible** or **Uncertain** case, then choose **Recalibrate QC concerns…**.
Describe the fitting problem and confirm orientation, coordinate scale and
input quality were checked. Preparation happens in a worker with progress;
it creates a separate sibling project and does not launch a numerical run.

Every recorded concern is mandatory. The previous pilot cohort, up to two
explicitly plausible controls, and additional shape-diversity cases are retained
where available. At most 20 pilot subjects are supported; preparation refuses
to drop required cases if that cap is exceeded. Required inclusion does not
label an animal a biological outlier. Run/analysis manifest hashes, inspection
bindings, decisions, reason and the parent plan identify the source. The request
is hash-bound and copied into the resumable study. Original meshes, template,
atlas, QC decisions and PCA are not overwritten or selectively replaced.

The successor uses the **already staged/aligned coordinates**, never repeats
GPA, and starts from the previous effective parameter values. It tests a finite
11-candidate grid in four sequential stages, up to 150 iterations per run:

1. Attachment width: 0.5, 1, 2 times the previous value.
2. Deformation width and control-point spacing together: 0.5, 1, 2 times.
3. Noise standard deviation: 0.5, 1, 2 times.
4. Integration time points: 1, 2 times.

This is a bounded local follow-up, not a joint factorial search or proof that
the optimum was found. Earlier selections stay fixed in later stages. There
is no AFK selection or automatic outward expansion here: inspect the chosen
candidate's reconstructions of **all pilot cases** before advancing each stage.
Numerical eligibility and visual approval are both required. No larger
deformation is automatically equated with anatomical failure.

The initial template remains unchanged; this workflow is not automatic template
search. Explicit initial control-point files require a separately reviewed
diagnostic. If none of the options is anatomically defensible, stop and review
alignment, geometry, template suitability and model limitations. Do not force
a visually rejected case into the morphospace or endlessly widen parameters.

The final selected configuration retains the **entire cohort** for a new common
atlas, followed by QC and fresh analysis. A repaired individual reconstruction
must not be spliced into the old PCA. This adaptive follow-up uses failed cases
to calibrate and is therefore **not independent validation**. Old and new
results remain separate and reopening the project retains the required cohort.

## Sequential stages

Only one parameter block changes in each stage. Values selected in earlier
stages remain locked.

### 1. Surface-detail and deformation-scale screen

The attachment center is the measured smallest relevant feature. If no feature
is measured, the declared fine/balanced/coarse intent supplies the center. It
is not silently raised to the four-edge sampling diagnostic. Six
logarithmically spaced attachment scales span the declared center, the median
mesh edge, and the conservative four-edge scale. Each is paired with local,
center, and global deformation screens, producing 18 combined candidates.
Together with five deformation refinements, five noise candidates, and three
time-point candidates, the standard strict pilot contains 31 resumable atlas
runs. This is intentionally a scientific calibration workload rather than a
quick preset picker.

The combined screen prevents a superficially attractive attachment width from
being evaluated under only one arbitrary deformation width. Finer-than-four-
edge candidates remain allowed, but their sampling sensitivity is measured and
reported.

### 2. Deformation locality and control density

Five logarithmically spaced candidates refine the declared
local/balanced/global deformation range after the combined screen. Deformation
width and initial control-point spacing move together.

The automatic route compares the declared-intent-centered candidates using the
published multi-metric assessment. Any move toward a smaller, more local model
is explicitly reported as a provisional evidence-based recommendation, not an
automatically discovered biological truth.

### 3. Data fit versus regularity

Noise candidates test fit-first, center, and regularity-first weights.
Candidate evidence is evaluated as a Pareto problem using residual,
deformation-energy, distortion, and runtime metrics.

DiffeoForge exposes all Pareto candidates. The base balanced score has recorded
weights, but automatic selection additionally requires stability under weight
perturbation, independent rank aggregation, and pilot-subject bootstrap. A
single score is never represented as automatic scientific validation.
A candidate is ineligible if execution, convergence, mesh validity, or required
metrics fail. Visual QC is optional, but an explicitly recorded visual failure
also makes that candidate ineligible.

For the attachment, deformation/control-spacing, and noise stages, DiffeoForge
also compares the provisional winner with the exact minimum and maximum values
present in the immutable plan. The assessment stores `bounded`, `not_bounded`,
or `not_evaluated` plus machine-readable `parameter:minimum` and
`parameter:maximum` flags. A boundary result can still be Pareto-optimal and
robust within the tested grid, but it cannot be described or automatically
used as an enclosed optimum.

The **Collect more evidence** action deterministically derives up to two
logarithmic neighbors beyond each winning boundary. Deformation width and
control-point spacing remain coupled. The proposal has its own SHA-256
fingerprint bound to the immutable source plan and assessment, and holds all
other selected stage values fixed. The desktop asks the researcher to declare
the feasible outward limit for every affected parameter, previews the new
candidates and destination, and then creates a separately bound successor
study and starts it. The proposal itself remains a planning artifact: its displayed
candidates have not been executed and are not represented as safe until that
successor runs them and combines their evidence with the preserved source
pilot. Preserved candidates stay complete, so only the newly added neighbors
execute before reassessment.

The declared feasibility limits apply to the complete outward-search lineage,
not just its first successor. If the preferred value remains on the new search
boundary, the automatic route derives another deterministic immutable sibling,
imports the already verified evidence, and runs only its new neighbors. This
continues until the winner is interior or the declared safety limit prevents a
further candidate. It fails closed rather than overwriting an existing sibling,
crossing a safety limit, inventing a wider limit, or describing a boundary
winner as an enclosed optimum. Every successor records its round number,
lineage root, limits, hashes, and source event chain.

### 4. Numerical integration accuracy

The selected scientific parameters remain fixed while 10, 20, and 30 time
points are compared. Choose the smallest count whose atlas, objective, and
residuals agree with the next finer discretization within predeclared
tolerances.

## Full-cohort gate

Before manuscript use:

1. repeat the selected settings on the complete full-resolution cohort;
2. inspect every registration-quality outlier;
3. document convergence or the iteration cap;
4. compare atlas geometry and PCA subspaces with neighboring retained settings;
5. record final researcher approval separately from the pilot plan.

Passing the pilot robustness gate means that the winner is stable **within the
tested pilot design**. It does not prove universal optimality. A strong methods
claim must report the tested search domain, QC metrics, robustness thresholds,
ambiguous stages, full-cohort confirmation, and any independent anatomical
landmarks or biological group labels used for external validation.

## Reproducible command line

The same plan and execution state machine can be used without Qt. First create
or embed the plan, then initialize a study from the resulting project YAML:

```powershell
diffeoforge reference-calibration-plan "C:\aligned-meshes" `
  --units millimeter `
  --surface-detail fine `
  --deformation-scale local `
  --smallest-relevant-feature 0.18 `
  --pilot-subjects 8 `
  --output "C:\study\parameter-calibration"
```

The mesh folder may contain supported VTK, PLY, OBJ, or STL surfaces. By
default, the command requires one unambiguous file named `template` and treats
the other supported files as subjects. Use `--template` and
`--subject-pattern` to make the selection explicit.

Outputs:

- `parameter-calibration-plan.json`;
- `parameter-calibration-plan.html`;
- `parameter-calibration-plan.sha256`;
- `aligned-mesh-recommendation.json`, containing the complete geometry
  observations to which the plan fingerprint is bound.

An existing export is never replaced unless `--force` is supplied.

```powershell
diffeoforge reference-calibration-study-init "C:\project\atlas.yaml" `
  --output "C:\project\calibration\pilot" `
  --pilot-max-iterations 150

diffeoforge reference-calibration-study-run `
  "C:\project\calibration\pilot" `
  --complete

diffeoforge reference-calibration-study-status `
  "C:\project\calibration\pilot"

diffeoforge reference-calibration-study-review `
  "C:\project\calibration\pilot" `
  --select attachment-02
```

If an attachment/deformation/control-spacing winner remains on a tested
boundary, freeze a successor only after declaring a positive feasibility
interval for every reported boundary parameter:

```powershell
diffeoforge reference-calibration-study-extend `
  "C:\project\calibration\pilot" `
  --output "C:\project\calibration\pilot-attachment-extension-01" `
  --limit attachment_kernel_width=0.001:0.6 `
  --limit deformation_kernel_width=0.01:1.2 `
  --limit initial_control_point_spacing=0.01:1.2 `
  --outward-steps 2

diffeoforge reference-calibration-study-run `
  "C:\project\calibration\pilot-attachment-extension-01"
```

For a noise-boundary successor, supply only its reported parameter, for
example `--limit noise_std=0.0001:0.5`. The command refuses missing, duplicate,
unordered, or exceeded limits and never overwrites a destination. It copies
the bound pilot inputs, imports completed source metrics with their event
hashes, and prepares configs for the combined candidate set. The ordinary
study runner skips preserved candidates and executes only the new outward
neighbors. Loading or continuing a successor stops if its source manifest
or event chain changes. Both the regular run and `--complete` pause at the
current stage for visual review.

Record a passing visual review of every pilot specimen for the chosen
candidate before using `reference-calibration-study-review --select`.
Omitting the flags keeps saved reviews. Unreviewed alternatives remain
`not_performed`. Repeat `--approve CANDIDATE_ID` to confirm recorded passes
or `--reject CANDIDATE_ID` to veto an alternative. Conflicting decisions
stop selection before the next stage is prepared. Update the specimen
review to revise a saved decision.

`study.json` and its SHA-256 bind the plan, copied pilot inputs, source
configuration, launcher, and pilot iteration cap. `events.jsonl` is an
append-only hash chain containing candidate attempts, verified metrics,
visual-QC status, selection mode, and selections.
The completed study adds `selected/pilot-calibration-report.json` and
`selected/pilot-calibration-report.html`, both hash-bound by the terminal event.
Cancellation preserves completed candidates and each interrupted attempt.

A calibration holds one execution lock per study through all candidate
checks and publication of the stage result. Other windows and command-line
clients may inspect the study. A competing start stops before it can record
another attempt. Different studies can run independently.

After an unexpected shutdown, check the original worker before continuing.
Keep the execution marker and the run directory together with the journal.
An unfinished candidate or a backend whose shutdown cannot be verified
blocks further fits. Recovering a verified completed native fit resumes
only its remaining checks. Recovery never grants visual approval.

Automatic evidence currently includes:

- an explicitly labelled symmetric nearest-vertex surface-distance QC proxy,
  using deterministic bounded sampling; this is not Deformetrica's Current or
  Varifold attachment objective;
- resampling-sensitivity of that geometric proxy;
- final logged attachment and regularity magnitudes;
- final-atlas triangle validity and p95 absolute log area distortion relative
  to the starting template;
- explicit Deformetrica optimizer stop-signal classification and runtime;
- neighboring-atlas RMS and relative objective/residual differences for the
  integration stage.

For integration comparisons, keep the full candidate run directories together
with the study journal. New entries record the atlas path relative to the
run's `output/` directory and the SHA-256 of the measured mesh. Each comparison
checks the local run, its output inventory and the bytes used for RMS.
Older absolute paths identify an inventory entry only. DiffeoForge never
opens an atlas at its former location to fill a gap. If the match is ambiguous
or the evidence has changed, restore the original run from a verified copy.
Other inputs linked outside the study may still need their original locations.

The desktop keeps these exact technical measurements behind **Show technical
measurements** so a new user first sees the experimental question and the
observed trade-off. Progressive disclosure changes presentation only: the
verified values and their interpretation limits remain available and
selectable for methods reporting.

## Scientific and implementation boundary

### Targeted follow-up when one reconstruction is implausible

A large deformation is not, by itself, an anatomical failure. The regularity
term is part of the model's fit-versus-complexity trade-off, not a biological
verdict. Increasing expected disparity does not guarantee a defensible fit.
Inspect the original and reconstructed surface, alignment, input identity,
topology, local distortion and optimizer stop signal together. Check whether
the problematic specimen was actually included in the original pilot subset.

Before repeating an entire atlas, a bounded **in-sample diagnostic** can isolate
the attachment/regularity trade-off:

For prospective binding, controlled warm/zero initialization comparisons,
singleton compatibility and endpoint-only diagnostic output, see the
[fixed-basis diagnostic protocol](FIXED_BASIS_REGISTRATION_DIAGNOSTICS.md).

1. Preserve the completed atlas, its QC decisions and PCA unchanged. Copy and
   hash-bind its learned template, control points and selected aligned inputs
   into a separate diagnostic directory. Include the problematic specimen and
   explicitly chosen comparison specimens; unreviewed is not equivalent to
   visually approved.
2. Freeze both the learned template and control points. Use identical initial
   momenta, subject order, runtime, integration settings and optimization caps
   for every candidate. Default zero-momentum initialization is not a resume
   of the original fitted momenta and can follow a different optimizer path.
3. First vary only noise standard deviation, for example the existing value,
   half and one quarter. In the same attachment model these multiply the
   attachment coefficient by 1, 4 and 16; they do not guarantee correspondingly
   improved geometry. Kernel widths and control-point spacing stay fixed.
4. Compare geometric residuals, anatomical overlays, distortion and convergence
   per specimen. Do not rank different noise settings by raw total objective
   values, because the objective's weighting changes. Stop on execution failure;
   do not silently expand the grid or approve QC.

This diagnostic is conditional on the old atlas and uses previously fitted
subjects. It is neither an untouched holdout test nor a new group atlas. A
promising setting still needs a common full-cohort run and human QC. Do not
replace one subject's momenta with a separately tuned fit and present the mixed
results as the original coherent atlas morphospace. If attachment weighting is
insufficient, investigate deformation scale, initialization/template dependence
or a topology mismatch in a separately declared comparison.

For preliminary mesh-symbol morphospaces, retain the exported scores and their
method identity. State whether symbols depict observed meshes or model
reconstructions, use a common view, disclose any per-symbol size normalization,
and use leaders when symbols are displaced for readability. Carry unresolved
QC caveats forward; a communication figure does not approve an atlas.

For distance-focused mesh-symbol figures of selected PC pairs, center the image
itself on each unchanged exported score, rather than centering an image-plus-label
box. Use equal axis units and a common physical score scale across panels. Small,
aspect-preserving symbols and a separate numbered specimen key reduce clutter
without moving observations. If symbols need additional shrinking in a dense
region, disclose this display-only adjustment and keep score coordinates fixed.
Check rendered symbol centers and overlaps, retain
all scored subjects, label each component's explained variation, and bind the
source meshes, score table, PCA method and current review record by hashes. These
are projections into the selected PC planes, not full shape-space distances.
Keep private figure deliveries and specimen-level provenance outside the public
repository; this presentation workflow does not require an atlas or PCA refit.

For dense cohorts, check number-label collisions separately from mesh-image
collisions: moving a label must not move its mesh. Verify the final PDF's actual
image draw count per panel against the score-row count, and round-trip the
delivered specimen key against the saved score table. An initializer copy is not
an additional observation; retain its original subject when it has an exported
score. If the current review record contains no specimen-level visual decisions,
state that explicitly instead of interpreting an empty screening flag list as
visual approval.

Keep delivered figures, PDFs, sharing archives, score keys and provenance in the
originating dataset/project folder alongside its existing run results. Verify
copied files by hash and provide links to that project-local delivery. A compact
local index can link the plots, atlas and PCA without duplicating run outputs;
an assistant's working-artifact directory should not be the sole result location.

An input-readiness audit should distinguish the current edge-based quality gates
from a vertex-manifold check. A mesh can have manifold edges and one connected
surface while separate local triangle fans meet at a single vertex. Confirm such
a finding from the vertex link before proposing a repair; record open boundaries
separately. A prior gate pass or an unchanged file hash is not evidence that this
additional check was performed. Preserve source geometry and existing landmarks
during diagnosis, and do not turn a readiness inspection into automatic repair.

When a vertex-fan split is authorized, write a separate input version and retain
the original. Verify exact equality of oriented triangle coordinates, preserve
the vertex/face mapping, and repeat the loader and topology checks on the saved
file. Coincident vertices may need separate indices; a format conversion that
welds them can undo the repair.

Inspect open boundary loops before filling them. Collinear loops do not bound a
surface patch, and crossings in a local projection are not proof of a 3D
self-intersection. A loop's signed vector area can cancel, so it must not be
reported as missing-surface area. Record any retained boundaries separately
from landmark-placement readiness; neither small boundary extent nor a topology
pass establishes anatomical validity or negligible downstream effects.

For a provisional starting template, compare cohort-central geometry together
with topology and full-mesh views. Size-normalized descriptors and sampled rigid
surface distances are initialization heuristics, not evidence that the eventual
atlas will preserve every local feature. Treat near-ties as uncertain and retain
the rationale for selecting one candidate.

If an owner requests a separate template copy so that its source remains a
subject, preserve bytes and verify both roles explicitly. The chosen template
path is excluded from subject selection; the original specimen path must still
be present. Select the alias before opening the landmark editor so that the
template and every subject receive rows under their actual filenames. Renaming
a mesh does not create matching landmark rows. This preparation does not approve
alignment or start a pilot/atlas.

### Matching-detail follow-up when local projections remain mismatched

A lower global surface-distance summary can coexist with a persistent local
anatomical error. A reconstructed surface is a deformed template, not a newly
segmented copy of the observed surface. Inspect the initial template, learned
template, observation and reconstruction in identical views when an unwanted
projection persists. Preserved mesh connectivity does not, by itself, imply
that the number of geometric protrusions must remain unchanged.

After an attachment-weight diagnostic, a separately authorized, bounded 2x2
comparison can test matching detail: halve and quarter the original attachment
kernel width, each paired with the previously examined half and quarter noise
standard deviation. Use the same declared in-sample cohort, learned template,
explicit control points, zero-momentum initialization and numerical limits.
Keep the template and control points frozen. Verify that only the two declared
parameters and administrative paths differ; preserve existing runs and reviews.
Execute the four candidates sequentially, stop on failure, and do not retry or
expand the grid automatically. Check disk headroom before every candidate.

Changing attachment width changes the data-term geometry and scale. The 4x and
16x noise-coefficient labels apply relative to the original noise at a fixed
attachment kernel; they do not imply equal effective fit strength across
kernels. Compare geometric and anatomical evidence, not raw total objectives.

Evaluate both directions of local surface mismatch, higher-percentile tails,
common-view overlays, template-relative distortion and numerical stop evidence.
Declare regions of interest from the observations before comparing candidate
outcomes, and report their definitions and sample counts. Check all comparison
specimens: a better global p95 can hide a worse p99 or a displaced local feature.
Neither a small global error nor no detected triangle self-intersections is
anatomical approval or proof of correct correspondence.

For an exploratory elongated-surface comparison, geometric end bands can be
defined from the observed surface's area-weighted longest principal axis, for
example the first and last 20% of its projected span. Fix the origin, axis sign,
cutoffs, view and scale for each observation before inspecting the new candidates.
These are geometric regions, not homologous anatomical landmarks; tied leading
eigenvalues and features outside the bands require explicit visual review.
Do not recalculate a separate coordinate frame or size normalization for each
reconstruction. Document any later region changes as sensitivity analyses.

Sample uniformly by triangle area in each direction. Assign each source sample
to its region, but measure distance to the **complete** opposite surface, not a
cropped target. Report both directions and their sample counts separately. If
pooling regional distances, give each direction half the total probability mass;
unequal region counts must not silently change that weighting. Specify the
quantile convention. An empty direction is undefined, and sparsely sampled tail
quantiles must be flagged rather than ranked. Repeat with an independent seed
to assess sampling sensitivity, not biological uncertainty. A sampled maximum
is not the exact Hausdorff distance. Keep quantitative distances on the full
triangulations even when overview rendering uses documented display copies.

If matching detail is insufficient, investigate deformation resolution with
adequate control-point support, or template dependence, in another separately
declared experiment. These are not implicit next jobs. A final common-cohort
atlas, human QC and shape-space stability comparison remain separate steps;
do not mix independently tuned subject momenta into one atlas PCA.

### Bounded deformation-support follow-up

With explicit authorization, separate support density from deformation scale
using two fixed-template diagnostic cases. Retain the previous matching settings
and original control-point coordinates; add a deterministic, padded lattice at
half the reference deformation width. Use the same explicit enlarged support
in both cases: first retain the reference deformation width, then halve it.
An explicit control-point file takes precedence over an initialization-spacing
setting: changing spacing alone does not densify a supplied point set.

Record lattice origin, bounds, padding, spacing, point count, deduplication rule
and template coverage; verify finite coordinates, original-point retention and
resource caps before launch. Hash-bind the explicit point file and confirm its
path in the generated engine XML. Use independent zero-momentum starts with the
same optimizer and numerical limits. Retaining the old basis at the old width
preserves its representability, not a guarantee of optimizer success. A narrower
deformation kernel changes the metric and regularization as well as locality.

Reuse the declared observation regions, full-resolution bidirectional distances,
common-view anatomy checks and comparison specimens. Run only the bounded cases,
sequentially, with stop-on-failure and no automatic parameter adoption. A promising
finer deformation still needs integration-sensitivity checks, anatomical review
and a common-cohort atlas before interpreting a replacement morphospace. Keep
template and optimizer-initialization effects separate from this comparison.

### Integration audit before a bounded adaptive-template comparison

With explicit authorization, re-integrate the stored final control points and
momenta before fitting another model. Keep the seed surface, deformation kernel,
precision, device mode and integration scheme fixed. Compare inclusive time grids
such as 20, 40 and 80 points over the same interval, from zero to one. First
reproduce each stored reconstruction on the original grid within a declared
roundoff tolerance. Read the real final endpoint; do not infer it from a setting
that a different backend command may ignore. Bind subject order to the dataset
XML, not file-system order or the order of a diagnostic selection list.

Use the installed deformation implementation, test zero flow and a simple known
translation, and record input/code hashes, endpoint time, grid size and finite
coordinates. Report area-weighted displacement between corresponding vertices,
tails and maxima, normalized by each observation's bounding-box diagonal. Set
screening thresholds and a refinement trend before inspecting the new endpoints.
These thresholds assess numerical sensitivity, not anatomical accuracy. A failed
screen stops that branch; a passing stored flow does not guarantee stability of
later refitted momenta. Re-audit any promising refitted flow.

If an authorized integration gate passes, a finite pair of small, in-sample atlas
fits can investigate practical template initialization. Allow template vertices
to update; use the same observation cohort, explicit padded control support,
zero-momentum initialization, matching parameters, numerical settings and caps
in both cases. Fix control-point positions if isolating the seed surface from
support optimization. A previously learned seed and an independently preselected
pilot medoid are possible starting surfaces. If their native triangulations
differ, disclose vertex count, sampling and discretization as confounds: this is
not a pure vertex-position or topology experiment. Do not silently remesh them.

Compare all selected observations, not merely the seed specimen's self-fit.
Preserve the observation-defined regions and views; inspect bidirectional local
residuals, unsupported projections, comparator harm, distortion, intersections
and optimizer termination. A decreasing objective is not anatomical approval.
Run only the declared cases, sequentially, with integrity checks and disk reserve;
stop on failure and after the finite pair. No automatic retry, expansion, winner,
full-cohort atlas or PCA follows. An unresolved case retains its QC caveat; never
hide the point or splice separately tuned momenta into an existing morphospace.

The workflow automates computation and a transparent provisional parameter
recommendation, not anatomical judgment. The balanced multi-metric score can
select an eligible candidate in the standard route because the candidate set is
already centered on the researcher's declared priorities. Its weights and
selection mode are preserved, and the report explicitly states that this is not
biological validation. Missing convergence evidence, invalid faces, missing
metrics, or an explicitly failed optional visual review make a candidate
ineligible. A visual review that was not performed is recorded as such and does
not by itself make a candidate ineligible. The original plan remains an
immutable `planned_not_executed` declaration; the selected full-cohort
configuration carries a separate completed calibration result bound to the final
selection event. No safe-preset or biological-validity claim exists until
prospective full-cohort and external validation are complete.
