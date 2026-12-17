function b = load_bundle_minimal(bundleDir)
%LOAD_BUNDLE_MINIMAL Read one T-maze session bundle without the rig code.
%   b = load_bundle_minimal(bundleDir) reads every stream that exists in the
%   session folder, prints a short summary, and returns a struct of tables and
%   arrays (table cells are strings exactly as written; convert what you need).
%
%   MATLAB twin of examples/load_bundle_minimal.py: same steps, and the
%   "Trap N" labels match docs/bundle-data-dictionary.md. Needs MATLAB R2020b
%   or newer, no toolboxes.
%
%   From a terminal, in the repository folder:
%     matlab -batch "addpath('examples'); load_bundle_minimal('<bundle_dir>');"

bundleDir = char(bundleDir);
while ~isempty(bundleDir) && any(bundleDir(end) == '/\')
    bundleDir(end) = [];
end
[~, sid] = fileparts(bundleDir);
manifest = struct();
manifestPath = fullfile(bundleDir, ['session_' sid '.json']);
if isfile(manifestPath)
    manifest = jsondecode(fileread(manifestPath));
end
if isfield(manifest, 'session_id')
    sid = manifest.session_id;
end

b = struct();
b.session_id = sid;
b.manifest = manifest;
b.streams = resolve_streams(manifest, bundleDir, sid);
% Absent label keys (every Cohort 1 bundle) mean a Phase 3 task session.
b.session_mode = 'phase3';
if isfield(manifest, 'session_mode') && ~isempty(manifest.session_mode)
    b.session_mode = manifest.session_mode;
end
b.format = struct();
if isfield(b.streams, 'format')
    b.format = jsondecode(fileread(b.streams.format));
end

b.serial = [];
if isfield(b.streams, 'serial_full')
    b.serial = read_serial(b.streams.serial_full);
    [b.polarity, b.polarity_source] = resolve_polarity(b.format, b.serial);
    b.sensor_events = sensor_events(b.serial, b.polarity);
end

keys = {'phase3_task', 'phase3_excursions', 'rules_task', 'camera_sidecar', ...
        'dlc_head', 'sync_led_events'};
for k = 1:numel(keys)
    b.(keys{k}) = [];
    if isfield(b.streams, keys{k})
        [h, t] = read_commented_csv(b.streams.(keys{k}));
        b.(keys{k}) = struct('header', h, 'rows', t);
    end
end

% Trap 2: a Repeat/Back or an uncued trip keeps the old attempt with
% superseded == 1; drop those rows before counting. Files older than
% docs/decisions/0119 have no superseded column: every row counts.
if ~isempty(b.phase3_task)
    t = b.phase3_task.rows;
    keep = true(height(t), 1);
    if ismember('superseded', t.Properties.VariableNames)
        keep = t.superseded ~= "1";
    end
    b.trials = t(keep, :);
    b.superseded = t(~keep, :);
end

b.clock_fit = [];
if isfield(b.streams, 'sync_clock_fit')
    b.clock_fit = load_clock_fit(b.streams.sync_clock_fit);
end

% From format 12 a session can have no video or several video segments
% (docs/decisions/0314); camera_sidecar is then segment 1 only, never the
% whole session. Empty for an older bundle (its one video is video/<id>.mp4).
b.has_video_block = isfield(manifest, 'video') && isstruct(manifest.video) ...
    && isfield(manifest.video, 'segments');
b.video_segments = [];
if b.has_video_block
    b.video_segments = manifest.video.segments;
end

print_summary(b);
end


% ------------------------------------------------- Trap 4: absolute stream paths

function streams = resolve_streams(manifest, bundleDir, sid)
% Manifest streams rebased onto this folder, plus files found by their usual
% name when the manifest does not list them (manifests before schema 6 never
% list the DLC head file or the camera stats).
streams = struct();
if isfield(manifest, 'streams')
    names = fieldnames(manifest.streams);
    for k = 1:numel(names)
        value = manifest.streams.(names{k});
        if strcmp(names{k}, 'camera_codec') || ~ischar(value)
            continue
        end
        [p, ours] = rebase_stream(value, bundleDir, sid);
        if ours && (isfile(p) || isfolder(p))
            streams.(names{k}) = p;
        end
    end
end
conv = struct( ...
    'phase3_task', {{'task/phase3_%s.csv'}}, ...
    'phase3_excursions', {{'task/phase3_%s_excursions.csv'}}, ...
    'rules_task', {{'task/rules_%s.csv'}}, ...
    'serial_full', {{'serial/serial_%s.csv', 'serial/sensors_%s.csv'}}, ...
    'camera_sidecar', {{'video/%s.csv'}}, ...
    'dlc_head', {{'video/%s_dlc_head.csv'}}, ...
    'camera_stats', {{'video/%s_camera_stats.json'}}, ...
    'format', {{'config/format.json'}}, ...
    'sync_clock_fit', {{'sync/clock_fit_%s.json'}}, ...
    'sync_led_events', {{'sync/led_events_%s.csv'}});
names = fieldnames(conv);
for k = 1:numel(names)
    if isfield(streams, names{k})
        continue
    end
    candidates = conv.(names{k});
    for c = 1:numel(candidates)
        p = fullfile(bundleDir, strrep(sprintf(candidates{c}, sid), '/', filesep));
        if isfile(p)
            streams.(names{k}) = p;
            break
        end
    end
end
end

function [p, ours] = rebase_stream(p, bundleDir, sid)
% From schema 6 paths are relative to the bundle and are joined on. Older
% manifests (all of Cohort 1) store absolute rig-PC paths; keep the part after
% the <session_id> folder and put it under this copy of the bundle.
isAbs = startsWith(p, {'/', '\'}) || (numel(p) > 2 && p(2) == ':');
if ~isAbs
    p = fullfile(bundleDir, strrep(p, '/', filesep));
    ours = true;
    return
end
parts = strsplit(strrep(p, '\', '/'), '/');
idx = find(strcmp(parts, sid), 1, 'last');
ours = ~isempty(idx);
if ours
    p = fullfile(bundleDir, parts{idx + 1:end});
end
end


% ------------------------------------------------------------ Trap 1: '#' lines

function [header, t] = read_commented_csv(path)
% '#' lines are metadata, not data; the first other line is the column row.
% Two header styles: '# key: value' and '# word key=value key=value'.
lines = readlines(path);
lines(strtrim(lines) == "") = [];
header = containers.Map('KeyType', 'char', 'ValueType', 'char');
i = 1;
while i <= numel(lines) && startsWith(lines(i), "#")
    text = strtrim(extractAfter(lines(i), 1));
    k = strfind(text, ": ");
    key = "";
    if ~isempty(k)
        key = extractBefore(text, k(1));
    end
    if key ~= "" && ~contains(key, " ") && ~contains(key, "=")
        header(char(key)) = char(strtrim(extractAfter(text, k(1) + 1)));
    else
        tokens = split(text);
        for j = 1:numel(tokens)
            kv = split(tokens(j), "=");
            if numel(kv) >= 2 && kv(1) ~= ""
                header(char(kv(1))) = char(join(kv(2:end), "="));
            end
        end
    end
    i = i + 1;
end
if i > numel(lines)
    t = table();
    return
end
columns = split(lines(i), ",")';
data = lines(i + 1:end);
n = numel(columns);
try
    cells = split(data, ",");
    if numel(data) == 1
        cells = cells';
    end
    assert(size(cells, 2) == n);
catch
    cells = strings(numel(data), n);              % rows of unequal length
    for r = 1:numel(data)
        c = split(data(r), ",")';
        m = min(n, numel(c));
        cells(r, 1:m) = c(1:m);
    end
end
t = array2table(cells, 'VariableNames', cellstr(columns));
end


% ------------------------------------------------------------- serial file

function s = read_serial(path)
% Rows are '<host ISO at receipt>,<firmware ms>,<TYPE>,<fields...>' with a
% TYPE-dependent field count. segment counts firmware clock restarts (ms going
% backwards): a clock fit has one offset per segment (Trap 6). Count them over
% the WHOLE file, from its first line.
lines = readlines(path);
n = numel(lines);
iso = strings(n, 1); ms = nan(n, 1); type = strings(n, 1);
fields = cell(n, 1); segment = zeros(n, 1);
seg = 0; prev = NaN; m = 0;
for k = 1:n
    line = lines(k);
    if strtrim(line) == "" || startsWith(line, "#")
        continue
    end
    parts = split(line, ",");
    if numel(parts) < 3
        continue
    end
    v = str2double(parts(2));
    if isnan(v)
        continue
    end
    if ~isnan(prev) && v < prev - 1
        seg = seg + 1;
    end
    prev = v;
    m = m + 1;
    iso(m) = parts(1); ms(m) = v; type(m) = parts(3);
    fields{m} = parts(4:end); segment(m) = seg;
end
s = struct('iso', iso(1:m), 'ms', ms(1:m), 'type', type(1:m), ...
           'segment', segment(1:m));
s.fields = fields(1:m);
end


% ------------------------------------------------- Trap 3: beam/lick polarity

function [pol, source] = resolve_polarity(fmt, s)
% corrected: S,<i>,1 = beam broken, L,<i>,1 = tongue contact. legacy_inverted
% (firmware before v8): 1 is the RESTING state. 'unknown' (bundles before
% docs/decisions/0200): the firmware version in the serial capture decides.
if isfield(fmt, 'sensor_polarity') && any(strcmp(fmt.sensor_polarity, ...
        {'corrected', 'legacy_inverted'}))
    pol = fmt.sensor_polarity;
    source = 'format.json';
    return
end
proto = NaN;
source = 'serial PROTO/VERSION line';
for k = find(s.type == "PROTO" | s.type == "VERSION")'
    if ~isempty(s.fields{k})
        proto = str2double(s.fields{k}(1));
        if ~isnan(proto)
            break
        end
    end
end
if isnan(proto) && isfield(fmt, 'firmware_proto') && isnumeric(fmt.firmware_proto) ...
        && ~isempty(fmt.firmware_proto)
    proto = fmt.firmware_proto;
    source = 'format.json firmware_proto';
end
if isnan(proto)
    % No version recorded (before firmware v9): the active state is the brief one.
    pol = infer_polarity_from_durations(s);
    source = 'inferred from beam/lick durations';
    if isempty(pol)
        error('load_bundle_minimal:polarity', ['beam/lick polarity unknown; see ' ...
              'docs/bundle-data-dictionary.md (Trap 3)']);
    end
    return
end
if proto >= 8
    pol = 'corrected';
else
    pol = 'legacy_inverted';
end
end

function pol = infer_polarity_from_durations(s)
% A beam crossing or a lick lasts well under two seconds, the resting state
% minutes. Each sensor compares its longest span in state 0 and in state 1 and
% votes when one is 5 times the other; the answer is the unanimous vote, else
% ''. Same rule as the rig's tmaze.core.sync.spans.infer_polarity.
last = containers.Map(); longest = containers.Map();
for k = find(s.type == "S" | s.type == "L")'
    f = s.fields{k};
    if numel(f) < 2 || ~any(strtrim(f(2)) == ["0", "1"])
        continue
    end
    sensor = char(s.type(k) + strtrim(f(1)));
    bit = char(strtrim(f(2)));
    if isKey(last, sensor)
        p = last(sensor);
        if ~strcmp(p{2}, bit) && p{3} == s.segment(k)
            key = [sensor '=' p{2}];
            d = s.ms(k) - p{1};
            if isKey(longest, key), d = max(d, longest(key)); end
            longest(key) = d;
        end
    end
    last(sensor) = {s.ms(k), bit, s.segment(k)};
end
votes = [0 0];                                     % [state 0 brief, state 1 brief]
for sensor = keys(last)
    k0 = [sensor{1} '=0']; k1 = [sensor{1} '=1'];
    if ~isKey(longest, k0) || ~isKey(longest, k1)
        continue
    end
    if longest(k1) >= 5 * longest(k0)
        votes(1) = votes(1) + 1;
    elseif longest(k0) >= 5 * longest(k1)
        votes(2) = votes(2) + 1;
    end
end
pol = '';
if votes(1) > 0 && votes(2) == 0
    pol = 'legacy_inverted';
elseif votes(2) > 0 && votes(1) == 0
    pol = 'corrected';
end
end

function e = sensor_events(s, pol)
% Beam (S) and lick (L) edges; active = beam broken / tongue on the port.
activeBit = "0";
if strcmp(pol, 'corrected')
    activeBit = "1";
end
idx = find((s.type == "S" | s.type == "L") & cellfun(@numel, s.fields) >= 2);
e = struct('ms', s.ms(idx), 'segment', s.segment(idx), 'kind', s.type(idx), ...
           'iso', s.iso(idx));
e.index = strings(numel(idx), 1);
e.active = false(numel(idx), 1);
for k = 1:numel(idx)
    f = s.fields{idx(k)};
    e.index(k) = f(1);
    e.active(k) = strtrim(f(2)) == activeBit;
end
end


% ------------------------------------------- Trap 5: the 16-bit frame counter

function out = unwrap_block_ids(ids)
% cam_block_id runs 1..65535 then restarts at 1; add 65535 per restart so the
% difference between two values is the true number of frames between them.
% Each id moves from the previous one by the shortest step around the cycle,
% forward or back: DLC head rows can be one frame out of order, also right at a
% restart (65533, 1, 65535, 3), and that must not count as two restarts
% (docs/decisions/0250). A blank id (NaN) stays NaN and is stepped over, so it
% does not turn every later value into NaN.
out = ids;
last = NaN;
for k = 1:numel(ids)
    if isnan(ids(k))
        continue
    end
    if isnan(last)
        last = ids(k);
    else
        step = mod(ids(k) - last, 65535);
        if step > floor(65535 / 2)
            step = step - 65535;
        end
        last = last + step;
    end
    out(k) = last;
end
end


% ------------------------------------------------------ Trap 6: the clock fit

function fit = load_clock_fit(path)
% sync/clock_fit_<id>.json: cam_ticks = offset(segment) + rate * fw_ms.
% Only trust a fit whose verdict is 'ok'. fit.bounds lists each firmware clock
% segment (first/last host time, fitted or not); fits written before December
% 2026 have none (they all have one segment).
doc = jsondecode(fileread(path));
names = fieldnames(doc.fit.offsets);               % jsondecode turns "0" into x0
fit.segments = cellfun(@(n) str2double(erase(n, 'x')), names);
fit.offsets = cellfun(@(n) doc.fit.offsets.(n), names);
fit.rate = doc.fit.rate;
fit.verdict = doc.verdict;
fit.bounds = struct('segment', {}, 'first_host_iso', {}, 'last_host_iso', {}, ...
                    'first_host_unix_s', {}, 'last_host_unix_s', {}, ...
                    'first_fw_ms', {}, 'last_fw_ms', {}, 'fitted', {});
if isfield(doc, 'segment_bounds') && ~isempty(doc.segment_bounds)
    sb = doc.segment_bounds;
    if ~iscell(sb)                % a struct array; a cell if the entries' fields differ
        sb = num2cell(sb);
    end
    for k = 1:numel(sb)
        fit.bounds(k) = struct('segment', sb{k}.segment, ...
            'first_host_iso', sb{k}.first_host_iso, 'last_host_iso', sb{k}.last_host_iso, ...
            'first_host_unix_s', sb{k}.first_host_unix_s, ...
            'last_host_unix_s', sb{k}.last_host_unix_s, ...
            'first_fw_ms', sb{k}.first_fw_ms, 'last_fw_ms', sb{k}.last_fw_ms, ...
            'fitted', sb{k}.fitted);
    end
end
end

function ticks = fw_ms_to_cam_ticks(fwMs, segment, fit)
ticks = fit.offsets(fit.segments == segment) + fit.rate .* fwMs;
end

function miss = segment_mismatch_s(b, fwMs, hostUnixS)
% Seconds between an event's host time and where this segment's clocks put it;
% NaN if the event cannot belong to it: its firmware ms must be in the
% segment's range (give or take 1 s) and its host time within 5 s of the
% segment's host-minus-firmware offset. Serial host stamps are arrival times
% (never early), so the smaller of the first- and last-line offsets is used.
% Same rule as the rig's tmaze.core.sync.clockfit (docs/decisions/0251).
miss = NaN;
if fwMs < b.first_fw_ms - 1000 || fwMs > b.last_fw_ms + 1000
    return
end
offset = min(b.first_host_unix_s - b.first_fw_ms / 1000, ...
             b.last_host_unix_s - b.last_fw_ms / 1000);
m = abs(hostUnixS - fwMs / 1000 - offset);
if m <= 5
    miss = m;
end
end

function seg = only_segment(fit)
if numel(fit.bounds) <= 1 && numel(fit.segments) == 1
    seg = fit.segments;
elseif isempty(fit.bounds)
    error('load_bundle_minimal:segments', ['clock fit has several segments but ' ...
          'no segment_bounds: re-run python -m tmaze.tools.sync_fit <bundle> --refit']);
else
    error('load_bundle_minimal:segments', ...
          'clock fit has several segments: pass a segment or a host time');
end
end

function seg = segment_of_event(fit, fwMs, hostUnixS)
% The firmware clock segment of an event stamped fwMs on the Arduino and
% hostUnixS (POSIX s) on the PC; NaN when no segment fits both. Not "the
% segment that started last before this time": a trial file's *_iso is when
% the PC acted, which can come before the new segment's first line arrived.
if isempty(fit.bounds)
    seg = only_segment(fit);
    return
end
seg = NaN; best = Inf;
for k = 1:numel(fit.bounds)
    m = segment_mismatch_s(fit.bounds(k), fwMs, hostUnixS);
    if ~isnan(m) && m < best
        best = m; seg = fit.bounds(k).segment;
    end
end
end

function ticks = apply_clock_fit(fit, fwMs, segment, hostUnixS)
% Firmware ms -> camera ticks. segment, else segment_of_event with hostUnixS
% (the event's host time), else the only one; pass [] for what you do not
% have. NaN when no segment fits or it has no offset (no LED blinks matched).
if ~isempty(segment)
    seg = segment;
elseif ~isempty(hostUnixS)
    seg = segment_of_event(fit, fwMs, hostUnixS);
else
    seg = only_segment(fit);
end
ticks = NaN;
if ~isnan(seg) && any(fit.segments == seg)
    ticks = fw_ms_to_cam_ticks(fwMs, seg, fit);
end
end

function [fwMs, seg] = invert_clock_fit(fit, ticks, segment, hostUnixS)
% Camera ticks -> firmware ms and segment (the inverse of apply_clock_fit).
% With hostUnixS (a video frame's sidecar host_unix_s) each fitted segment is
% tried and kept only if the firmware ms it gives fits it; NaN when none does.
fwMs = NaN; seg = NaN;
if isempty(segment) && ~isempty(hostUnixS) && ~isempty(fit.bounds)
    best = Inf;
    for k = 1:numel(fit.bounds)
        s = fit.bounds(k).segment;
        if ~any(fit.segments == s)
            continue
        end
        f = (ticks - fit.offsets(fit.segments == s)) / fit.rate;
        m = segment_mismatch_s(fit.bounds(k), f, hostUnixS);
        if ~isnan(m) && m < best
            best = m; seg = s; fwMs = f;
        end
    end
    return
end
if ~isempty(segment)
    seg = segment;
else
    seg = only_segment(fit);
end
if any(fit.segments == seg)
    fwMs = (ticks - fit.offsets(fit.segments == seg)) / fit.rate;
end
end

function t = host_iso_to_unix(iso)
% Host ISO stamp -> POSIX seconds. Stamps without a UTC offset (before format
% v4) are read as the PC's local time.
iso = char(iso);
if ~isempty(regexp(iso, '[+-]\d\d:\d\d$', 'once'))
    d = datetime(iso, 'InputFormat', 'yyyy-MM-dd''T''HH:mm:ss.SSSXXX', 'TimeZone', 'UTC');
else
    d = datetime(iso, 'InputFormat', 'yyyy-MM-dd''T''HH:mm:ss.SSS', 'TimeZone', 'local');
end
t = posixtime(d);
end


% ------------------------------------------------------------- summary

function print_summary(b)
fprintf('session %s  mode=%s\n', b.session_id, b.session_mode);
fprintf('streams found: %s\n', strjoin(sort(fieldnames(b.streams))', ', '));
if ~isempty(b.serial)
    fprintf('serial: %d lines, %d firmware clock segment(s); polarity=%s (%s)\n', ...
            numel(b.serial.ms), max([b.serial.segment; 0]) + 1, b.polarity, ...
            b.polarity_source);
end
if ~isempty(b.phase3_task)
    o = b.trials.outcome;
    acc = sum(o == "CORRECT") / sum(o == "CORRECT" | o == "INCORRECT");
    fprintf('trials: %d counted, %d superseded, %d UNCUED; accuracy %.1f%%\n', ...
            height(b.trials), height(b.superseded), sum(o == "UNCUED"), 100 * acc);
end
if ~isempty(b.phase3_excursions)
    % proto 1 files (Cohort 1, before docs/decisions/0239) mark every stem trip 'scored'.
    proto = 1;
    if isKey(b.phase3_excursions.header, 'proto')
        proto = str2double(b.phase3_excursions.header('proto'));
    end
    fprintf('excursions: %d rows, proto=%d\n', height(b.phase3_excursions.rows), proto);
end
if ~isempty(b.rules_task)
    fprintf('rules events: %d rows\n', height(b.rules_task.rows));
end
fit = b.clock_fit;
if ~isempty(fit)
    fprintf('clock fit: verdict=%s rate=%.3f ticks/ms segments=%s\n', fit.verdict, ...
            fit.rate, mat2str(fit.segments'));
    for k = 1:numel(fit.bounds)
        note = '';
        if ~fit.bounds(k).fitted
            note = ' (no offset: cannot be placed on video)';
        end
        fprintf('  segment %d: %s .. %s%s\n', fit.bounds(k).segment, ...
                fit.bounds(k).first_host_iso, fit.bounds(k).last_host_iso, note);
    end
    if ~isempty(b.serial) && ~isempty(fit.bounds) ...
            && max([b.serial.segment; 0]) + 1 ~= numel(fit.bounds)
        fprintf(['  WARNING: the serial file has %d segment(s) by this script''s ' ...
                 'count but the clock fit lists %d; trust the clock fit''s list\n'], ...
                max([b.serial.segment; 0]) + 1, numel(fit.bounds));
    end
end
if b.has_video_block
    fprintf('video segments: %d\n', numel(b.video_segments));
    if numel(b.video_segments) > 1
        fprintf('  WARNING: the video sidecar below is segment 1 only, not the whole session\n');
    end
end
if isempty(b.camera_sidecar)
    return
end
frames = b.camera_sidecar.rows;
if ~ismember('cam_block_id', frames.Properties.VariableNames)
    fprintf('video sidecar: %d frames\n', height(frames));
    return
end
ids = str2double(frames.cam_block_id);
fprintf('video sidecar: %d frames, %d cam_block_id restart(s)\n', height(frames), ...
        sum(diff(ids) < -floor(65535 / 2)));
if ~isempty(b.dlc_head)
    % DLC head files written since December 2026 already carry the unwrapped
    % value; from format 8 the sidecar does too, counted from the same start
    % frame, so join on both columns (docs/decisions/0252).
    dlcHas = ismember('cam_block_id_unwrapped', b.dlc_head.rows.Properties.VariableNames);
    if dlcHas
        dlcIds = str2double(b.dlc_head.rows.cam_block_id_unwrapped);
    else
        dlcIds = unwrap_block_ids(str2double(b.dlc_head.rows.cam_block_id));
    end
    if dlcHas && ismember('cam_block_id_unwrapped', frames.Properties.VariableNames)
        frameIds = str2double(frames.cam_block_id_unwrapped);
    else
        frameIds = unwrap_block_ids(ids);
    end
    fprintf('DLC head rows joined to frames: %d\n', sum(ismember(frameIds, dlcIds(~isnan(dlcIds)))));
end
if isempty(fit)
    return
end
% cam_timestamp (~1.7e16 ns) is above 2^53, so a double keeps it to about 2 ns:
% fine at the millisecond scale of this fit.
camT = str2double(frames.cam_timestamp);
if ~isempty(b.sync_led_events) && numel(fit.segments) == 1
    ev = b.sync_led_events.rows;
    ev = ev(ev.firmware_ms ~= "", :);
    pred = fw_ms_to_cam_ticks(str2double(ev.firmware_ms), fit.segments, fit);
    res = (str2double(ev.cam_timestamp) - pred) ./ fit.rate;
    fprintf('clock fit check: max |computed - recorded residual| = %.4f ms over %d LED edges\n', ...
            max(abs(res - str2double(ev.residual_ms))), height(ev));
end
e = b.sensor_events;
k = find(e.active & ismember(e.segment, fit.segments), 1);
if ~isempty(k)
    ticks = apply_clock_fit(fit, e.ms(k), [], host_iso_to_unix(e.iso(k)));
    if isnan(ticks)
        fprintf('first active %s%s at fw %d ms -> not placed (no segment fits)\n', ...
                e.kind(k), e.index(k), e.ms(k));
    else
        [~, j] = min(abs(camT - ticks));
        fprintf('first active %s%s at fw %d ms -> video frame %s\n', e.kind(k), ...
                e.index(k), e.ms(k), frames.frame_idx(j));
    end
end
end
