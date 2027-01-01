"""Run-local joint stopping observer for the qualified production optimizer."""

from diffeoforge.reference_atlas_stop import DEFAULT_GRADIENT_TOLERANCE

REPORT_NAME = "stopping-criteria.json"
CSV_NAME = "Stopping criteria summary.csv"
STATE_DIRECTORY = "stopping-states"
CHECKPOINT_KEY = "diffeoforge_stopping_v1"
FIXED_KEY = "diffeoforge_fixed_parameters_v1"
LIVE_PREFIX = "DiffeoForge stopping criteria: "


def criteria(policy, limit):
    """Distinguish the rule and its numerical tolerance across continuations."""
    items = {}

    def add(mode, value=None):
        if mode == "morphospace_stability":
            name = mode
            spec = {key: policy[key] for key in (
                "window_iterations", "long_window_iterations", "check_interval",
                "cohort_threshold_percent", "specimen_threshold_percent",
            )}
        elif mode == "iteration_target":
            name, spec = f"{mode}_{limit}", {"limit": limit}
        else:
            tag = "1e-6" if value == 1e-6 else repr(float(value))
            if mode == "deformetrica_convergence" and value == 1e-4:
                tag = "1e-4"
            name = mode.removesuffix("_convergence") + "_" + tag
            spec = {"tolerance": float(value)}
        items[name] = {"mode": mode, **spec}
        return name

    if policy["monitor"]:
        add("deformetrica_convergence", 1e-4)
        add("deformetrica_convergence", 1e-6)
        add("gradient_convergence", DEFAULT_GRADIENT_TOLERANCE)
        add("morphospace_stability")
    primary = add(policy["mode"], policy.get("tolerance"))
    return primary, items


def adapter_source(policy, limit, context):
    primary, rules = criteria(policy, limit)
    return (
        SOURCE
        + f"\n_df_st_context = {context!r}\n_df_st_primary = {primary!r}\n"
        + f"_df_st_rules = {rules!r}\n"
        + "_df_st_install()\n"
    )


# Embedded in the protected adapter. Keep Python 3.8 syntax and rely only on
# the already installed production solver, measurement and checkpoint hooks.
SOURCE = r'''
import csv as _df_st_csv
import io as _df_st_io


def _df_st_metrics(parameters, gradient, objective, previous, origin, need_gradient):
    # The 4.3.0 test uses multiplication. The quotient is descriptive only.
    difference = None if previous is None else _df_ms_math.fabs(previous - objective)
    reference = _df_ms_math.fabs(origin - objective)
    if (not _df_ms_math.isfinite(reference) or difference is not None
            and not _df_ms_math.isfinite(difference)):
        raise FloatingPointError("Nonfinite objective difference")
    ratio = difference / reference if reference and difference is not None else None
    if ratio is not None and not _df_ms_math.isfinite(ratio):
        ratio = None
    maximum = scale = measure = None
    if need_gradient:
        with _df_ms_np.errstate(over="raise", invalid="raise"):
            maximum = max(float(_df_ms_np.max(_df_ms_np.abs(g) * _df_ms_np.maximum(
                1., _df_ms_np.abs(parameters[k])))) for k, g in gradient.items())
        scale = max(1., reference)
        measure = maximum / scale
        if not _df_ms_math.isfinite(measure):
            raise FloatingPointError("Nonfinite scaled gradient")
    return dict(initial_objective=origin, previous_objective=previous, objective=objective,
                relative_change=ratio, gradient_measure=measure, gradient_max=maximum,
                gradient_scale=scale)


def _df_st_test(rule, row):
    mode = rule["mode"]
    if mode == "deformetrica_convergence":
        if row["previous_objective"] is None:
            return None
        delta = _df_ms_math.fabs(row["previous_objective"] - row["objective"])
        baseline = _df_ms_math.fabs(row["initial_objective"] - row["objective"])
        return delta < rule["tolerance"] * baseline
    if mode == "gradient_convergence":
        threshold = rule["tolerance"] * row["gradient_scale"]
        if not _df_ms_math.isfinite(threshold) or threshold <= 0.:
            raise FloatingPointError("Invalid scaled-gradient tolerance")
        return row["gradient_max"] <= threshold
    if mode == "iteration_target":
        return row["iteration"] >= rule["limit"]
    if mode != "morphospace_stability":
        raise RuntimeError("Unknown stopping rule")
    short = row["morphospace"]
    if short is None:
        return None
    long = short["long_window"]
    if (short["window_iterations"] != rule["window_iterations"]
            or long["window_iterations"] != rule["long_window_iterations"]
            or short["status"] != "measured" or long["status"] != "measured"):
        return None
    return short["stable"] and long["stable"]


def _df_st_monitor_issue(session):
    """Diagnose missing measurements, never slow progress or a failed threshold."""
    policy = session.policy
    step = session.accepted
    if (policy["mode"] != "morphospace_stability" or not policy.get("unlimited_iterations")
            or step <= session.entry):
        return None
    interval = policy["check_interval"]
    short, long = policy["window_iterations"], policy["long_window_iterations"]

    def measured(row):
        return (row["status"] == "measured" and row["window_iterations"] == short
                and row["long_window"]["status"] == "measured"
                and row["long_window"]["window_iterations"] == long)

    if measured(session.observations[-1]):
        return None
    # A missing baseline (including an all-zero initial atlas) can make a
    # provisional comparison unavailable for hundreds of valid steps. Check
    # usability of the current matrices independently of any old anchors.
    # A self-comparison is diagnostic only and never enters a stop decision.
    if step - session.origin >= 3 * interval:
        for at in (step, step - interval, step - 2 * interval):
            distances = session.cache.get(at, (None, None))[1]
            if (distances is not None and compare_distances(
                    distances, distances, session.labels)["status"] == "measured"):
                break
        else:
            return "missing_distances"
    # Intermittent gaps can prevent a complete triplet indefinitely without
    # ever losing three successive matrices. Allow a full window to rebuild.
    if step - session.origin >= 2 * long:
        for row in reversed(session.observations):
            if row["iteration"] < step - long:
                break
            if (row["iteration"] - session.origin) % interval == 0 and measured(row):
                return None
        return "missing_comparisons"
    return None


def _df_st_fixed(estimator):
    model = estimator.statistical_model
    fixed = {}
    if model.freeze_template:
        fixed.update(model.get_template_data())
    if model.freeze_control_points:
        fixed["control_points"] = model.get_control_points()
    if model.freeze_momenta:
        fixed["momenta"] = model.get_momenta()
    if set(fixed).intersection(estimator.current_parameters):
        raise RuntimeError("A free parameter was also marked fixed")
    for value in fixed.values():
        if (value.dtype != _df_ms_np.float64 or not value.size
                or not _df_ms_np.isfinite(value).all()):
            raise RuntimeError("Invalid frozen atlas parameters")
    return fixed


def _df_st_extend(estimator, session, state):
    if isinstance(session, _df_st_Session):
        state["diffeoforge_fixed_parameters_v1"] = _df_st_fixed(estimator)
        if session.latest is not None:
            if session.latest["iteration"] != session.accepted:
                raise RuntimeError("Checkpoint and stopping measurements disagree")
            state["diffeoforge_stopping_v1"] = dict(
                version=1, run_id=_df_st_context["run_id"], iteration=session.accepted,
                previous_objective=session.latest["previous_objective"],
                **{name: session.latest[name] for name in _df_st_times})


_df_st_times = ("optimization_seconds", "elapsed_seconds", "monitoring_seconds",
                "storage_seconds")


def _df_st_sync(directory):
    if hasattr(_df_ms_os, "O_DIRECTORY"):
        fd = _df_ms_os.open(str(directory), _df_ms_os.O_RDONLY | _df_ms_os.O_DIRECTORY)
        try:
            _df_ms_os.fsync(fd)
        finally:
            _df_ms_os.close(fd)


def _df_st_copy(source, destination, expected):
    if source.is_symlink() or not source.is_file():
        raise RuntimeError("Missing or linked atlas state")
    with source.open("rb") as reader, destination.open("xb") as writer:
        _df_ms_shutil.copyfileobj(reader, writer)
        writer.flush()
        _df_ms_os.fsync(writer.fileno())
    if _df_ms_digest(destination) != expected:
        raise RuntimeError("Copied stopping state changed")


def _df_st_publish_directory(root, iteration, populate):
    parent = root / "stopping-states"
    target = parent / ("iteration-%d" % iteration)
    if parent.is_symlink() or target.exists() or target.is_symlink():
        raise RuntimeError("Refusing to overwrite an existing stopping state")
    staging = _df_ms_pathlib.Path(_df_ms_tempfile.mkdtemp(dir=str(parent), prefix=".saving-"))
    try:
        result = populate(staging)
        _df_st_sync(staging)
        # Renaming a populated directory cannot replace another populated
        # directory. Concurrent writers have independent staging areas.
        _df_ms_os.rename(str(staging), str(target))
        _df_st_sync(parent)
        return result
    finally:
        if staging.is_dir():
            _df_ms_shutil.rmtree(staging)


def _df_st_save(session, names):
    iteration = session.accepted
    source = _df_ms_pathlib.Path(session.estimator.state_file)
    digest = _df_ms_digest(source)

    def populate(directory):
        _df_st_copy(source, directory / "deformetrica-state.p", digest)
        state = dict(version=1, context=_df_st_context, run_id=_df_st_context["run_id"],
                     iteration=iteration, criteria=names, policy=session.policy,
                     measurement=session.latest, checkpoint_sha256=digest,
                     joint_origin_iteration=session.origin, observations=session.observations,
                     subject_labels=session.labels, deformation_kernel_width=session.width)
        path = directory / "state.json"
        _df_ms_atomic(path, lambda stream: stream.write(_df_ms_json_bytes(state)))
        return dict(run_id=state["run_id"], iteration=iteration, checkpoint_sha256=digest,
                    state_sha256=_df_ms_digest(path))

    return _df_st_publish_directory(session.root, iteration, populate)


def _df_st_csv_payload(session, terminal):
    output = _df_st_io.StringIO(newline="")
    writer = _df_st_csv.writer(output, lineterminator="\n")
    values = ("optimization_seconds", "elapsed_seconds", "objective", "attachment",
              "regularity", "weighted_fit_error", "relative_change", "gradient_measure")
    writer.writerow(["atlas_id", "run_id", "criterion", "rule", "tolerance", "limit",
                     "cohort_threshold_percent", "specimen_threshold_percent",
                     "primary", "status", "tracking_start_iteration", "history_unknown",
                     "first_iteration", "first_observed_iteration",
                     "measurement_iteration", *values, "cohort_percent_200",
                     "max_subject_percent_200", "cohort_percent_400",
                     "max_subject_percent_400", "storage_status", "state_path",
                     "state_run_id", "stop_reason"])
    for key, rule in session.criteria.items():
        iteration = session.hits.get(key)
        info = session.states.get(str(iteration))
        row = session.hit_rows.get(key, session.latest) or {}
        short = row.get("morphospace") or {}
        windows = [short, short.get("long_window", {})]
        percentages = [window.get(field) if window.get("window_iterations") == span else None
                       for window, span in zip(windows, (200, 400))
                       for field in ("cohort_percent", "max_subject_percent")]
        late = session.tracking[key] > session.origin
        if iteration is not None:
            status = "reached"
        elif session.failed or terminal and terminal["reason"] in (
                "backend_failure", "numerical_failure"):
            status = "evaluation_failed"
        elif late:
            status = "unknown_before_tracking"
        elif key in session.evaluated:
            status = "not_reached"
        else:
            status = "not_evaluable"
        saved = "not_applicable"
        if iteration is not None:
            saved = "saved" if info else "failed" if session.failed else "disabled"
        elif session.failed:
            saved = "failed"
        line = [_df_st_context["atlas_id"], _df_st_context["run_id"], key, rule["mode"],
                rule.get("tolerance"), rule.get("limit"), rule.get("cohort_threshold_percent"),
                rule.get("specimen_threshold_percent"), key == _df_st_primary, status,
                session.tracking[key], late, None if late else iteration, iteration,
                row.get("iteration"),
                *(row.get(field) for field in values), *percentages, saved,
                "stopping-states/iteration-%d/state.json" % iteration if info else None,
                info["run_id"] if info else None, terminal["reason"] if terminal else "running"]
        writer.writerow("NA" if value is None else value for value in line)
    return output.getvalue().encode("utf-8")


class _df_st_Session(_df_ms_Session):
    def __init__(self, estimator, policy, labels, width):
        self.started = _df_ms_time.perf_counter()
        self.base = dict.fromkeys(_df_st_times, 0.)
        self.costs = {"monitoring_seconds": 0., "storage_seconds": 0.}
        self.saves = []
        self.final_times = None
        self.latest = None
        self.failed = False
        self.monitor_error = None
        self.deferred = True
        self.previous = None
        self.hits, self.states, self.hit_rows = {}, {}, {}
        self.criteria = dict(_df_st_rules)
        self.evaluated = set()
        super().__init__(estimator, policy, labels, width)
        self.start = self.accepted
        self.entry = self.accepted
        self.tracking = dict.fromkeys(self.criteria, self.start)
        self.summary = self.root / "stopping-criteria.json"
        self.csv = self.root / "Stopping criteria summary.csv"
        self.monitored = policy["monitor"]
        if self.monitored:
            (self.root / "stopping-states").mkdir()
        if _df_opt_restore:
            with self.charge("storage_seconds"):
                self.restore_stopping()
        elif _df_st_context["seed_sha256"] is not None:
            raise RuntimeError("Stopping history requires the corresponding optimizer state")

    @_df_ms_contextlib.contextmanager
    def charge(self, name):
        start = _df_ms_time.perf_counter()
        accounted = sum(self.costs.values())
        try:
            yield
        finally:
            elapsed = _df_ms_time.perf_counter() - start
            self.costs[name] += max(0., elapsed - (sum(self.costs.values()) - accounted))

    def times(self):
        elapsed = _df_ms_time.perf_counter() - self.started
        return dict(optimization_seconds=self.base["optimization_seconds"]
                    + max(0., elapsed - sum(self.costs.values())),
                    elapsed_seconds=self.base["elapsed_seconds"] + elapsed,
                    **{k: self.base[k] + t for k, t in self.costs.items()})

    def restore_stopping(self):
        with open(self.estimator.state_file, "rb") as stream:
            saved = _df_opt_pickle.load(stream)
        metadata = saved.get("diffeoforge_stopping_v1")
        if (metadata is None and self.accepted > self.origin
                and not _df_st_context["history_unknown"]):
            raise RuntimeError("Missing previous-objective provenance")
        if metadata is not None:
            if metadata["version"] != 1 or metadata["iteration"] != self.accepted:
                raise RuntimeError("Stopping checkpoint iteration mismatch")
            self.previous = metadata["previous_objective"]
            if self.previous is not None and not _df_ms_math.isfinite(self.previous):
                raise RuntimeError("Invalid saved previous objective")
            for key in self.base:
                value = metadata[key]
                if not _df_ms_math.isfinite(value) or value < 0:
                    raise RuntimeError("Invalid saved optimizer timing")
                self.base[key] = value
            fixed = _df_st_fixed(self.estimator)
            prior = saved["diffeoforge_fixed_parameters_v1"]
            if (prior.keys() != fixed.keys() or any(
                    not _df_ms_np.array_equal(prior[k], v) for k, v in fixed.items())):
                raise RuntimeError("Saved frozen parameters differ from the current atlas")
        seed_sha = _df_st_context["seed_sha256"]
        if seed_sha is None:
            return
        engine = self.root.parent / "engine"
        path = engine / "stopping-seed.json"
        if path.is_symlink() or _df_ms_digest(path) != seed_sha:
            raise RuntimeError("The protected stopping history changed")
        seed = _df_ms_json.loads(path.read_text(encoding="utf-8"))
        if (seed["version"] != 1 or seed["joint_origin_iteration"] != self.origin or
                seed["context"]["model_signature"] != _df_st_context["model_signature"]):
            raise RuntimeError("The stopping history belongs to another trajectory")
        if not self.monitored and seed["states"]:
            raise RuntimeError("Cannot discard inherited scientific snapshots")
        timing = seed.get("timings")
        if timing and (seed.get("latest") or {}).get("iteration") == self.accepted:
            for key, current in self.base.items():
                value = timing[key]
                if not _df_ms_math.isfinite(value) or value < current:
                    raise RuntimeError("Inconsistent cumulative stopping time")
                self.base[key] = value
        self.start = seed["tracking_start_iteration"]
        self.evaluated.update(seed["evaluated"])
        self.tracking.update(seed["tracking"])
        self.criteria.update(seed["criteria"])
        for index, info in seed["states"].items():
            iteration = info["iteration"]
            if not 0 <= iteration <= self.accepted or str(iteration) != index:
                raise RuntimeError("Invalid inherited stopping iteration")
            source = engine / "stopping-states" / ("iteration-%d" % iteration)
            if source.is_symlink() or source.parent.is_symlink():
                raise RuntimeError("Linked inherited stopping state")

            def copy(directory):
                _df_st_copy(source / "state.json", directory / "state.json", info["state_sha256"])
                _df_st_copy(source / "deformetrica-state.p", directory / "deformetrica-state.p",
                            info["checkpoint_sha256"])
                return _df_ms_json.loads((directory / "state.json").read_text(encoding="utf-8"))

            state = _df_st_publish_directory(self.root, iteration, copy)
            if (state["iteration"] != iteration or state["run_id"] != info["run_id"]
                    or state["checkpoint_sha256"] != info["checkpoint_sha256"]
                    or self.observations[:len(state["observations"])] != state["observations"]):
                raise RuntimeError("Inherited state differs from the accepted history")
            self.states[index] = info
            for key, hit in seed["hits"].items():
                if hit == iteration:
                    self.hit_rows[key] = state["measurement"]
                    self.hits[key] = hit
        if self.hits != seed["hits"]:
            raise RuntimeError("Incomplete inherited stopping states")

    def snapshot(self):
        with self.charge("monitoring_seconds"):
            return super().snapshot()

    def check_interrupt(self):
        # The first SIGINT is deferred from derivative handoff to the durable
        # decision. Trial evaluations and all other boundaries stay unchanged.
        if not self.deferred:
            super().check_interrupt()

    def can_stop(self, row):
        # The old observer runs here before the new raw derivative is handed
        # off. Defer the decision to the common post-derivative boundary.
        return False

    def observe(self, gradient):
        try:
            with self.charge("monitoring_seconds"):
                if self.latest is not None:
                    if self.accepted != self.latest["iteration"] + 1:
                        raise RuntimeError("Stopping observation is not sequential")
                    self.previous = self.latest["objective"]
                estimator = self.estimator
                current = float(estimator.current_log_likelihood)
                if self.previous is not None and not current > self.previous:
                    raise RuntimeError("Invalid previous accepted objective")
                scheduled = (self.accepted - self.origin) % self.policy["check_interval"] == 0
                morph = self.observations[-1] if scheduled else None
                if morph is not None and morph["iteration"] != self.accepted:
                    raise RuntimeError("Missing scheduled morphospace observation")
                gradient_needed = self.monitored or self.policy["mode"] == "gradient_convergence"
                row = _df_st_metrics(estimator.current_parameters, gradient, current,
                                     self.previous, float(self.opt_origin), gradient_needed)
                row.update(iteration=self.accepted, attachment=float(estimator.current_attachment),
                           regularity=float(estimator.current_regularity),
                           weighted_fit_error=-float(estimator.current_attachment),
                           morphospace=morph)
                decisions = {k: _df_st_test(v, row) for k, v in _df_st_rules.items()}
                issue = _df_st_monitor_issue(self) if scheduled else None
                self.evaluated.update(k for k, hit in decisions.items() if hit is not None)
                names = [k for k, hit in decisions.items() if hit and k not in self.hits]
                if decisions[_df_st_primary]:
                    mode = self.policy["mode"]
                    self.reason = {"iteration_target": "iteration_limit",
                                   "morphospace_stability": "morphospace_stable"}.get(
                                       mode, "native_tolerance")
                elif (row["gradient_max"] == 0. if gradient_needed else
                      all(not _df_ms_np.any(block) for block in gradient.values())):
                    self.reason = "exact_stationarity"

            row.update(self.times())
            self.latest = row
            for key in names:
                self.hits[key] = self.accepted
                self.hit_rows[key] = row
            if self.monitored and (names or self.accepted == self.start or issue):
                self.save(names)
            if (names or self.accepted == self.entry or scheduled or self.reason
                    or self.accepted % estimator.print_every_n_iters == 0):
                progress = dict(iteration=self.accepted, primary=self.policy["mode"],
                                primary_id=_df_st_primary, hits=self.hits, tracking=self.tracking,
                                tracking_start_iteration=self.start,
                                joint_origin_iteration=self.origin,
                                relative_change=row["relative_change"],
                                gradient_measure=row["gradient_measure"])
                _df_ms_logger.info("DiffeoForge stopping criteria: %s",
                                   _df_ms_json_bytes(progress).decode("ascii").strip())
            if names or self.accepted == self.entry:
                self.publish_stopping()
        except BaseException:
            self.failed = True
            raise
        finally:
            self.deferred = False
        self.check_interrupt()
        if issue:
            # The derivative, step sizes, first hits and accepted parameters
            # are now consistent. Let the usual failure path persist them.
            self.failed = True
            self.monitor_error = issue
            detail = ("three consecutive distance matrices were unusable"
                      if issue == "missing_distances" else
                      "no complete comparison was available for an entire additional window")
            raise RuntimeError(
                "Morphospace monitoring failed at iteration %d because %s. "
                "Stability is unconfirmed. Check specimen identities, momenta and "
                "control points before resuming." % (self.accepted, detail))

    def save(self, names, checkpoint_ready=False):
        index = str(self.accepted)
        if index in self.states:
            return
        start = _df_ms_time.perf_counter()
        with self.charge("storage_seconds"):
            if not checkpoint_ready:
                self.estimator._dump_state_file()
            self.states[index] = _df_st_save(self, names)
        self.saves.append(dict(iteration=self.accepted,
                               seconds=_df_ms_time.perf_counter() - start))

    def publish_stopping(self):
        terminal = None
        if self.terminal:
            regular = {"iteration_limit", "morphospace_stable", "native_tolerance"}
            criterion = _df_st_primary if (
                self.terminal["reason"] in regular and self.reason == self.terminal["reason"]
            ) else None
            terminal = dict(self.terminal, criterion=criterion)
            if self.monitor_error:
                terminal["monitor_error"] = self.monitor_error
        with self.charge("storage_seconds"):
            body = _df_st_csv_payload(self, terminal)
            _df_ms_atomic(self.csv, lambda f: f.write(body))
            payload = dict(version=1, context=_df_st_context, policy=self.policy,
                           primary=_df_st_primary, criteria=self.criteria,
                           joint_origin_iteration=self.origin, tracking_start_iteration=self.start,
                           tracking=self.tracking, evaluated=sorted(self.evaluated), hits=self.hits,
                           states=self.states, latest=self.latest, terminal=terminal,
                           timings=dict(self.final_times or self.times(), saves=self.saves),
                           failed=self.failed)
            _df_ms_atomic(self.summary, lambda f: f.write(_df_ms_json_bytes(payload)))

    def publish(self):
        super().publish()
        if self.terminal is not None:
            if (self.monitored and self.latest is not None and not self.failed
                    and self.terminal.get("checkpoint_sha256")):
                try:
                    self.save([], checkpoint_ready=True)
                except BaseException:
                    self.failed = True
                    self.publish_stopping()
                    raise
            if self.final_times is None:
                self.final_times = self.times()
            self.publish_stopping()

    def finish(self, reason, export):
        super().finish(reason, export)
        if reason == "native_tolerance":
            _df_ms_logger.info("DiffeoForge stopping rule met: %s", _df_st_primary)


class _df_st_Complete(Exception):
    """Stop only at an assessed, complete accepted point."""


def _df_st_install():
    global _df_ms_Session, _df_ms_rebind, _df_opt_initial_steps, _df_opt_next_gradient
    original_initial = _df_opt_initial_steps
    original_next = _df_opt_next_gradient
    original_dump = _df_ms_ga._dump_state_file

    def dump(estimator, *args, **kwargs):
        session = getattr(estimator, "_df_ms_session", None)
        if not isinstance(session, _df_st_Session):
            return original_dump(estimator, *args, **kwargs)
        with session.charge("storage_seconds"):
            return original_dump(estimator, *args, **kwargs)

    def initial(estimator, gradient):
        steps = original_initial(estimator, gradient)
        session = estimator._df_ms_session
        if isinstance(session, _df_st_Session):
            _df_sg_rates(gradient, steps)
            estimator.step = steps
            session.observe(gradient)
            if session.reason:
                raise _df_st_Complete()
        return steps

    def next_gradient(estimator, gradient):
        session = estimator._df_ms_session
        if not isinstance(session, _df_st_Session):
            return original_next(estimator, gradient)
        session.deferred = True
        original_next(estimator, gradient)
        session.observe(gradient)
        if session.reason == "native_tolerance":
            raise _df_st_Complete()

    def bind(*args):
        # The production solver still owns every search, gradient, step and
        # model update. Its original optimizer_convergence mode is never used
        # for v3 policies. Intercept only the completed derivative handoffs.
        update = _df_sg_bind(*args)

        def joint(estimator, *args, **kwargs):
            try:
                return update(estimator, *args, **kwargs)
            except _df_st_Complete:
                estimator._df_sg_preview = None
                if not estimator._df_ms_session.reason:
                    raise
        return joint

    _df_ms_Session = _df_st_Session
    _df_ms_ga._dump_state_file = dump
    _df_ms_rebind = bind
    _df_opt_initial_steps = initial
    _df_opt_next_gradient = next_gradient
'''
