"""Run-local joint preview for Deformetrica 4.3, with no second shooting pass."""

from diffeoforge.pilot_preview_assets import SOURCE

# Keep the sealed pilot publishers unchanged. Share their bounded file reads,
# model identity check and publisher setup, but no single-target optimizer hook.
_HEADER, _SEP, _ = SOURCE.partition(b"    def _request(self, expected=None):")
if not _SEP:
    raise RuntimeError("The live preview publisher header changed")


def _atlas_source(version: bytes, *, retry: bool, grid: bool = False) -> bytes:
    # Keep sealed v3 and v4 runs byte-identical, including their observer on resume.
    check = br'''
        if (not isinstance(request, dict)
                or set(request) != {'version', 'id', 'manifest_sha256', 'object_id',
                                    'vertex_count', 'indices', 'face_budget', 'subject_index'}'''
    selection = br'''
        target = dataset.deformable_objects[index][0]
        if sum(entry[0] is target for entry in dataset.deformable_objects) != 1:
            return None'''
    initial_guard = b"estimator.current_iteration < 1"
    if grid:
        # A proposed first step is evaluated at counter zero. Only its
        # post-acceptance callback can supply the positive iteration number.
        initial_guard += b" and not getattr(estimator, '_df_sg_pending', False)"
        check = br'''
        if not isinstance(request, dict):
            return None
        fields = {'version', 'id', 'manifest_sha256', 'object_id', 'vertex_count',
                  'indices', 'face_budget', 'subject_index'}
        if 'subject_indices' in request:
            fields.add('subject_indices')
            subjects = request['subject_indices']
            if (not isinstance(subjects, list) or not 1 <= len(subjects) <= 4
                    or any(type(i) is not int or not 0 <= i < len(self.subjects)
                           for i in subjects)
                    or len(set(subjects)) != len(subjects)
                    or subjects[0] != request.get('subject_index')):
                return None
        if (set(request) != fields'''
        selection = br'''
        if phase != 'joint' and 'subject_indices' in request:
            return None
        indices = request.get('subject_indices', (index,))
        # Map by object identity, independent of visit order. Reject aliases
        # within the selection or elsewhere in the native dataset.
        slots = {id(dataset.deformable_objects[i][0]): slot for slot, i in enumerate(indices)}
        matches = sum(id(entry[0]) in slots for entry in dataset.deformable_objects)
        if len(slots) != len(indices) or matches != len(slots):
            return None'''
    retain = consume = b""
    if retry:
        retain = br'''
        # Rejected line-search proposals drop their callback. Keep only
        # the request for the next proposal, never the rejected tensors.
        if getattr(estimator, '_df_sg_pending', False):
            self.ready = request'''
        consume = br'''
        if self.ready is active['request']:
            self.ready = None'''
    prefix = _HEADER.replace(b"pilot-live-preview-v2", version) + br'''
        data = _read_bounded(engine / 'data_set.xml', 16_777_216)
        if hashlib.sha256(data).hexdigest() != files['engine/data_set.xml']:
            raise ValueError('Preview dataset identity changed')
        self.subjects = tuple(row.attrib['id'] for row in ET.fromstring(data).findall('subject'))
        if not self.subjects or len(set(self.subjects)) != len(self.subjects):
            raise ValueError('Ambiguous native subject order')
        self.ready = None

    def _request(self):
        directory = self.directory.lstat()
        if (not stat.S_ISDIR(directory.st_mode)
                or getattr(directory, 'st_file_attributes', 0) & 0x400):
            return None
        info = self.request_path.lstat()
        if not _regular(info) or not -5 <= time.time() - info.st_mtime <= MAX_REQUEST_AGE:
            return None
        request = json.loads(_read_bounded(self.request_path, MAX_REQUEST_BYTES))''' + check + br'''
                or request['version'] != VERSION
                or request['manifest_sha256'] != self.manifest
                or request['object_id'] != self.object_id
                or type(request['subject_index']) is not int
                or not 0 <= request['subject_index'] < len(self.subjects)
                or type(request['face_budget']) is not int
                or request['face_budget'] not in FACE_BUDGETS
                or type(request['vertex_count']) is not int
                or not isinstance(request['id'], str)
                or re.fullmatch('[0-9a-f]{32}', request['id']) is None):
            return None
        rows = request['indices']
        if (not isinstance(rows, list) or not 3 <= len(rows) <= request['face_budget'] * 3
                or any(type(i) is not int or not 0 <= i < request['vertex_count'] for i in rows)
                or len(set(rows)) != len(rows)
                or (self.directory / ('stop-' + request['id'])).exists()):
            return None
        return request

    def _background(self, action, *args):
        # The optimizer never parses request JSON, waits for a writer, or
        # materializes display arrays. At most one read or write is in flight.
        def work():
            try:
                action(*args)
            except Exception:
                pass
            finally:
                self.busy = False

        self.busy = True
        try:
            threading.Thread(target=work, daemon=True, name='diffeoforge-joint-preview').start()
        except Exception:
            self.busy = False

    def _load(self):
        self.ready = self._request()

    def begin(self, estimator):
        now = time.monotonic()
        if self.busy or now < self.next_frame:
            return None
        if self.ready is None:
            if now >= self.next_poll:
                self.next_poll = now + POLL_SECONDS
                self._background(self._load)
            return None
        if ''' + initial_guard + br''':
            return None
        # A long gradient may span many renewals. The writer rechecks the
        # *current* lease before sampling, rather than expiring a cached read
        # before the next accepted step and starving a still visible viewer.
        request = self.ready
        self.ready = None
        model, dataset = estimator.statistical_model, estimator.dataset
        if model.name != 'DeterministicAtlas' or model.number_of_processes != 1:
            return None
        index = request['subject_index']
        phase = 'joint'
        if getattr(estimator, '_df_individual_initialization', False):
            # Only DiffeoForge's fixed-basis initializer has this explicit
            # marker. Its one-element dataset is indexed locally, but the
            # request and frame retain the full cohort index.
            if (not model.freeze_template or not model.freeze_control_points
                    or tuple(dataset.subject_ids) != (self.subjects[index],)
                    or len(dataset.deformable_objects) != 1):
                return None
            index = 0
            phase = 'initialization'
        elif (tuple(dataset.subject_ids) != self.subjects
              or len(dataset.deformable_objects) != len(self.subjects)):
            return None''' + selection + br'''
        objects = model.template.object_list
        if tuple(obj.type.lower() for obj in objects) != self.types:
            return None
        counts = [obj.get_number_of_points() for obj in objects]
        if counts[self.source_index] != request['vertex_count']:
            return None''' + retain
    observer = br'''
        return dict(request=request, iteration=int(estimator.current_iteration), phase=phase,
                    target=target, flow=model.exponential, offset=sum(counts[:self.source_index]),
                    size=sum(counts))

    def capture(self, active, flow, template_points, target):
        if (flow is not active['flow'] or target is not active['target']
                or flow.flow_is_modified or flow.shoot_is_modified):
            return
        if 'tensors' in active:
            active['tensors'] = None
            return
        # In this pinned implementation the next subject replaces the tensors.
        # Keep only detached views of the selected subject until the gradient
        # succeeds. These observation paths must never retain an autograd graph.
        template = template_points['landmark_points'].detach()
        points = flow.get_template_points()['landmark_points'].detach()
        controls = flow.control_points_t[-1].detach()
        if (tuple(template.shape) == tuple(points.shape) == (active['size'], 3)
                and controls.ndim == 2 and controls.shape[1] == 3):
            active['tensors'] = template, points, controls

    def finish(self, active, result):''' + consume + br'''
        if (active.get('tensors') is not None and math.isfinite(result[0])
                and math.isfinite(result[1]) and math.isfinite(result[0] + result[1])):
            self._background(self._publish, active['request'], active['iteration'],
                             active['phase'], active['offset'], *active['tensors'])

    def _publish(self, request, iteration, phase, offset, template, points, controls):
        if self._request() != request:
            return
        rows = [offset + i for i in request['indices']]
        current = template[rows, :].cpu().numpy()
        fit = points[rows, :].cpu().numpy()
        count = controls.shape[0]
        if count > MAX_CONTROLS:
            indices = np.linspace(0, count - 1, MAX_CONTROLS, dtype=np.int64).tolist()
            controls = controls[indices, :]
        markers = controls.cpu().numpy()'''
    extra, limit, renew = b"", b"2 * MAX_FRAME_BYTES", b""
    if grid:
        observer = _GRID_OBSERVER
        extra, limit = b", **extra", b"4 * MAX_FRAME_BYTES"
        # A joint step can take longer than the entire sampling interval.
        # Reuse the checked demand without spending another step polling.
        renew = b"\n                self.ready = request"
    return prefix + observer + br'''
        if not all(np.isfinite(a).all() for a in (current, fit, markers)):
            return
        temporary = self.directory / ('.frame-' + uuid.uuid4().hex + '.npz')
        try:
            with temporary.open('xb') as stream:
                np.savez(stream, id=np.asarray(request['id'], dtype='U32'),
                         version=np.asarray(VERSION, dtype='U32'),
                         phase=np.asarray(phase, dtype='U16'),
                         iteration=np.asarray(iteration, dtype=np.int64),
                         face_budget=np.asarray(request['face_budget'], dtype=np.int64),
                         subject_index=np.asarray(request['subject_index'], dtype=np.int64),
                         template=current, points=fit, controls=markers''' + extra + br''')
            if temporary.stat().st_size <= ''' + limit + br''' and self._request() == request:
                os.replace(temporary, self.directory / 'frame.npz')
                self.next_frame = time.monotonic() + FRAME_SECONDS''' + renew + br'''
        finally:
            try:
                temporary.unlink()
            except OSError:
                pass


_ATLAS_SHA256 = '03f3cd24a9bf42ed25ece7cf50757c089043ec2a514930fc1791c57f0568f7c1'


def _attach(publisher, gradient_ascent, atlas):
    # Production may compute a derivative before committing the proposal.
    # Defer its publication until the optimizer verifies that same object.
    evaluate = gradient_ascent._evaluate_model_fit
    deform = atlas._deform_and_compute_attachment_and_regularity
    local = threading.local()

    @functools.wraps(evaluate)
    def fitted(estimator, parameters, with_grad=False):
        if not with_grad:
            return evaluate(estimator, parameters, with_grad)
        active = None
        pending = getattr(estimator, '_df_sg_pending', False)
        try:
            if pending or parameters is estimator.current_parameters:
                active = publisher.begin(estimator)
        except Exception:
            pass
        local.active = active
        try:
            result = evaluate(estimator, parameters, with_grad)
        finally:
            local.active = None
        if active is not None:
            def publish():
                try:
                    if parameters is estimator.current_parameters:
                        active['iteration'] = int(estimator.current_iteration)
                        publisher.finish(active, result)
                except Exception:
                    pass
            if pending:
                estimator._df_sg_preview = publish
            else:
                publish()
        return result

    @functools.wraps(deform)
    def observed(*args, **kwargs):
        result = deform(*args, **kwargs)
        active = getattr(local, 'active', None)
        if active is not None:
            try:
                publisher.capture(active, args[0], args[1], args[7])
            except Exception:
                pass
        return result

    atlas._deform_and_compute_attachment_and_regularity = staticmethod(observed)
    gradient_ascent._evaluate_model_fit = fitted


def install(engine, guard_module=None, method='gradient_ascent'):
    if method != 'gradient_ascent':
        return
    from deformetrica.core.estimators.gradient_ascent import GradientAscent
    from deformetrica.core.models.deterministic_atlas import DeterministicAtlas

    for callback, digest in (
        (GradientAscent._evaluate_model_fit, _GA_SHA256),
        (DeterministicAtlas._deform_and_compute_attachment_and_regularity, _ATLAS_SHA256),
    ):
        source = inspect.getsourcefile(callback)
        if not source or hashlib.sha256(_read_bounded(Path(source), 262144)).hexdigest() != digest:
            return
    _attach(Publisher(engine), GradientAscent, DeterministicAtlas)
'''


_GRID_OBSERVER = br'''
        return dict(request=request, iteration=int(estimator.current_iteration), phase=phase,
                    slots=slots, samples=[None] * len(slots), flow=model.exponential,
                    offset=sum(counts[:self.source_index]), size=sum(counts))

    def capture(self, active, flow, template_points, target):
        slot = active['slots'].get(id(target))
        if slot is None or active.get('invalid'):
            return
        # A duplicate, failed or mismatched observation invalidates the whole
        # evaluation. Never fill gaps using endpoints from a different proposal.
        active['invalid'] = True
        if (active['samples'][slot] is not None or flow is not active['flow']
                or flow.flow_is_modified or flow.shoot_is_modified):
            return
        template = template_points['landmark_points']
        points = flow.get_template_points()['landmark_points']
        controls = flow.control_points_t[-1]
        if (tuple(template.shape) != (active['size'], 3) or points.shape != template.shape
                or controls.ndim != 2 or controls.shape[1] != 3):
            return
        # The pinned backend replaces the endpoint tensors between subjects.
        # Retain only detached views, with one shared template per gradient.
        if 'template' not in active:
            active['template'] = template.detach()
            active['control_count'] = controls.shape[0]
        elif controls.shape[0] != active['control_count']:
            return
        active['samples'][slot] = points.detach(), controls.detach()
        active['invalid'] = False

    def finish(self, active, result):
        if self.ready is active['request']:
            self.ready = None
        # The optimizer may keep the accepted callback until the next search.
        # Hand off its views to the sole worker and release them from the callback.
        template = active.pop('template', None)
        samples = active.pop('samples', None)
        if (active['iteration'] > 0 and template is not None and not active['invalid']
                and all(sample is not None for sample in samples)
                and math.isfinite(result[0]) and math.isfinite(result[1])
                and math.isfinite(result[0] + result[1])):
            self._background(self._publish, active['request'], active['iteration'],
                             active['phase'], active['offset'], template, samples)

    def _publish(self, request, iteration, phase, offset, template, samples):
        latest = self._request()
        if latest != request:
            self.ready = latest
            return
        rows = [offset + i for i in request['indices']]
        current = template[rows, :].cpu().numpy()
        count = samples[0][1].shape[0]
        indices = None
        if count > MAX_CONTROLS:
            indices = np.linspace(0, count - 1, MAX_CONTROLS, dtype=np.int64).tolist()
        fits, controls = [], []
        for points, endpoint in samples:
            fits.append(points[rows, :].cpu().numpy())
            if indices is not None:
                endpoint = endpoint[indices, :]
            controls.append(endpoint.cpu().numpy())
        extra = {}
        if 'subject_indices' in request:
            extra['subject_indices'] = np.asarray(request['subject_indices'], dtype=np.int64)
            fit, markers = np.stack(fits), np.stack(controls)
        else:
            fit, markers = fits[0], controls[0]'''


LEGACY_ATLAS_SOURCE = _atlas_source(b"pilot-live-preview-v3", retry=False)
ATLAS_SOURCE = _atlas_source(b"pilot-live-preview-v4", retry=True)
GRID_ATLAS_SOURCE = _atlas_source(b"pilot-live-preview-v5", retry=True, grid=True)
