# Satellite Studio V11: external agent guide

This guide is for an external AI agent helping a user in the **running, visible Studio V11 application**. The human remains the primary operator. Users can ask for help in an external agent or in the built-in Codex chat while a project workspace is active. Studio exposes a local command interface; it does not contain an AI model, model subscription, conversational reasoning service, or autonomous background agent. `tools/studio_agent_client.py` is a Python standard-library transport client requiring Python 3.10 or later. Engine installation and Earthdata sign-in use Studio's native workflows; the client supplies no separate installer or authentication system.

**Manual Studio remains usable with no AI connected.** An absent, disabled or expired agent connection must not block manual buttons, installation, downloads or analysis. Connecting defaults to `observe`: it permits observation and heartbeat, not workflow mutations. Nothing is searched, submitted, installed or analyzed merely because an agent connects. Switch to `assist` only to carry out the user's request for help, then return to observation when done. Releasing a connection does not cancel an already running download, remote job or analysis.

Commands update real Studio widgets and invoke the application's normal handlers on its GUI thread. Search, cost review, download progress and analysis remain visible in the application. Do not bypass these handlers by editing project files or submitting an equivalent remote request elsewhere and presenting that as a Studio action.

## Shared Codex chat

Open a project. In the workspace, choose **AI agent connection → Find agents → Codex**. The checkmark appears after authentication and the Studio handshake. Choose **Open chat in new window**. Drag its title bar onto the right edge of Studio to dock it, or drag it out to detach. Use the model selector in the composer to select a model available in your Codex account. Messages stream into the conversation along with user-facing progress and Studio tool results.

Choose **Open in Codex** to visit the same project chat in the desktop app. Studio uses the selected model and disables Computer Use for tasks it starts. If another client owns the conversation, Studio keeps your draft and retries when it can take the next turn. Each project resumes its own chat after switching workspaces or restarting Studio. The connection stays active while the chat is hidden. Returning home suspends project actions. Disconnecting or quitting Studio ends its connection.

While a Studio turn is running, send an additional instruction to steer it. Approval cards describe the requested action in plain language and let you allow or decline it. Answer follow-up questions on their chat cards. Requests owned by another client must be answered there. Click an activity summary to see commands, available output and file changes. Click a document link to open it or use its context menu to copy the path or open its folder.

Use `read_workbook` to inspect sheets and cell ranges. For a project analysis use `spatial_status`, `load_spatial_input`, `run_skater`, `link_settlement_workbook` and `save_spatial_result`. Read the returned status before the next step. Report requested and actual group counts, the number of plates with valid coordinates and the saved result. Preserve user-edited zone boundaries. These tools operate the native Studio workspace.

For a named local file or dataset, use `find_local` and poll `file_search_results`. A search without a root covers the project, Desktop, Downloads, Documents and OneDrive. The user can also specify a directory. Use `inspect_local_input` on the selected interferogram folder and wait for Data Check before MintPy validation and analysis. The project tools can also search ASF, prepare a processing review, and download and extract selected completed products. Paid HyP3 submissions use the existing Studio review.

## Connection, discovery and identity

1. Open Studio V11. Its AI connection control must be enabled. A listening endpoint alone is **not an agent connection**.
2. Read `%LOCALAPPDATA%/SatelliteStudioV11/control/discovery.json`. Follow its `session_file` to the selected process's `control/sessions/<pid>/session.json`. Do not assume a single top-level `control/session.json` or reuse an old V7 endpoint. Multiple application processes have separate sessions. Use `--session` to select a specific process when needed.
3. The session supplies `pid`, `enabled`, `token`, `requests_dir`, `responses_dir` and `protocol_file`. Read the published protocol or call `describe` before relying on a command or argument. Discovery files can outlive a process: only a successful response proves responsiveness.
4. Keep `token` in the local transport. Never print it, copy it into a prompt, put it in a command-line argument, upload it, commit it, or include it in a screenshot/report. Requests contain it only inside the same-user local control directory. This interface is not a security boundary against other programs running as the same Windows user.
5. Send `agent_connect` with a stable client identity. The default mode is `observe`. Only a successful claim creates the live agent badge. An open endpoint, client file, running model session or fabricated UI label must never be described as “connected.”
6. The exclusive lease expires after **60 seconds** without renewal. Send `heartbeat` about every **15 seconds while the orchestrator is actively working**, including while observing a long search/download/analysis. Heartbeats use the same top-level `client_id`. The CLI has no daemon; the caller owns this schedule. Each CLI invocation is one request.
7. Send `agent_disconnect` when finishing or handing control back. Do not retain or renew ownership after the agent has stopped. Disconnecting/lease expiry does not mean a previously started remote job or local analysis was canceled.

The CLI persists a non-secret identity in `control/agent_client.json`. Separate independent agents should use separate `--client-state` files or explicit `--client-id` values. Do not borrow another agent's identity or try to seize an active lease. Disabling control rotates the token and prevents claims/mutations; rediscover and explicitly reconnect after re-enabling or restarting. Never automatically replay a rejected or timed-out mutation.

When the AI connection feature is **disabled**, observation is disabled too: history, screenshots, catalogs, logs and native snapshots are rejected even with the new token. Only `describe` and minimal `status` remain available; disabled status contains connection state and `observation_enabled: false`, not project/UI details. This differs from an enabled but unclaimed endpoint, where authenticated safe readouts remain available. Neither state blocks the user's manual Studio work.

Confirm ownership from `status.agent_connection`: `enabled`, `connected`, `client_id`, `name` and `seconds_remaining`. `status.last_command_error` exposes the latest safe command failure. Connection is available even before an analysis engine exists. Disconnect or lease expiry releases ownership without rotating the session token; another explicit claim is still required.

From the source package root, with an actual Python installation:

```powershell
python tools/studio_agent_client.py discover
python tools/studio_agent_client.py status
python tools/studio_agent_client.py call describe --save .\protocol-observed.json
python tools/studio_agent_client.py connect --name Codex
python tools/studio_agent_client.py heartbeat
python tools/studio_agent_client.py mode assist
python tools/studio_agent_client.py mode observe
python tools/studio_agent_client.py disconnect
```

Global options precede the subcommand: `--session`, `--discovery`, `--client-id`, `--client-state`, `--timeout`. `--save` follows a subcommand and atomically writes sanitized JSON outside the control directory. `call` accepts `--args-file` or `--args-json`; prefer UTF-8 JSON files to avoid shell quoting. The client redacts credential fields and the actual session token from output. Exit codes: `0` success, `1` rejected/invalid request or local error, `2` CLI syntax error, `3` response timeout, `130` interrupted.

### Foreground observation client

```powershell
python tools/studio_agent_client.py watch --name Codex --interval 2
```

`watch` explicitly connects, chooses observation mode **once at startup**, then monitors status, bounded in-app history and the last 80 sanitized processing-log lines when the installed protocol exposes them. It prints JSON lines only for meaningful state changes, changed log tails or new events; the lease countdown alone is not a change. The default polling interval is 2 seconds, configurable from 1 to 10 seconds. Heartbeat is scheduled at most 15 seconds apart while the app responds. The caller can use `--duration SECONDS` for a finite observation session. Ctrl+C stops observation and attempts an explicit disconnect in `finally`; failure to confirm release is reported, and the server lease expires without further heartbeat. No workflow cancel command is sent.

This is a foreground connection client, **not a model reasoning process**. The app and ordinary `connect` command never spawn a watcher or background daemon. Starting a watcher does not make an external AI think about every event or automatically fix anything; the external AI application decides when to read the observations and how to answer the user's help request. To perform authorized help from the same identity, use `mode assist` and the dedicated commands. A running watcher keeps the current mode through heartbeat; it does not repeatedly force observation after another command switches mode. Return to `observe` after assistance. Independent agents need distinct identities and must respect the active connection owner.

## API-key entry without plaintext command arguments

The dedicated `set-key` command supports the application's existing **`vworld` and `google` map-key providers**. It is not an AI-model API-key feature; Earthdata authentication is a separate native sign-in workflow. Claim the live connection before entering a key. A user with an interactive terminal can enter a key without echo:

```powershell
python tools/studio_agent_client.py connect --name Codex
python tools/studio_agent_client.py mode assist
python tools/studio_agent_client.py set-key --provider vworld
```

The user types the key at the hidden prompt; do not put a real key after any CLI option. For an orchestrator that has a genuinely non-logging stdin channel, `set-key --provider google --secret-stdin` reads from that channel. Do not simulate it with `echo REAL_KEY`, a plaintext environment assignment, a shell-history entry or an exposed tool argument. A noninteractive terminal must explicitly use the stdin mode; the client refuses a hidden-prompt fallback that could echo input.

The client creates an exclusive random file directly under the selected endpoint's `secrets` directory. Before writing key bytes, it restricts the Windows file ACL to the current user (or mode `0600` on other platforms). The `set_api_key` request contains only `provider` and `secret_file` path. The server validates and consumes the one-use UTF-8 file before calling the existing encrypted key-storage helper. The client also removes any unconsumed file on rejection, timeout or interruption. File deletion is cleanup, not a guarantee of physical secure erasure. Never copy the secret into the request JSON, agent history, stdout, logs or a report. Keys must be 1–4096 UTF-8 bytes without internal whitespace/control characters.

Responses expose only the provider and `configured` flag. **Configured means a stored key exists; it does not prove that the provider accepted it, that billing is enabled, or that a map request succeeded.** Observe the actual map/provider result separately. A key may have been saved before a timeout, so inspect current status and the native outcome before retrying. A configured flag that was already true cannot prove which attempted replacement was stored.

## Wire protocol

Transport is **local files**, without a TCP listener. Write UTF-8 JSON to a temporary file in `requests_dir`, then atomically rename it to `<id>.json`. Maximum request size is 131072 bytes. IDs are unique ASCII letters/digits/underscore/hyphen, 1–64 characters. Never reuse an ID or edit a published request.

```json
{
  "id": "unique_request_id",
  "token": "LOCAL_TOKEN_READ_IN_MEMORY_NEVER_PRINT",
  "client_id": "stable_agent_identity",
  "command": "agent_connect",
  "args": {"client_id": "stable_agent_identity", "name": "Codex"}
}
```

Read the atomically written `responses_dir/<id>.json`. The envelope is `{"id":"...","ok":true,"result":{...}}` or `{"id":"...","ok":false,"error":"...","error_code":"..."}`. `error_code` may be omitted for some failures. Authentication is required for every command. Read commands such as `status`, `describe`, `catalog`, `screenshot`, `ui_snapshot`, `ui_history` and `read_run_log` do not claim ownership. Workflow mutations require the matching active lease in `assist` mode; connection lifecycle commands establish, renew or release that lease.

`accepted: true` means the handler accepted an action, not that a search, submission, transfer, validation or analysis completed. On timeout, retain the request ID and inspect its response, `status`, catalogs and native logs before deciding what happened. Never repeat `confirm_processing`, `download_jobs`, `create_project` or `run_analysis` just because a response is late.

## Command reference

The runtime `describe` response and `protocol_file` are authoritative for the installed version. Arguments below describe the V8 BURST workflow. `{}` means no arguments; unknown arguments are rejected. Numeric bounds and allowed values must match the runtime schema.

| Command | Arguments and behavior |
|---|---|
| `agent_connect` | `client_id`, `name`; same identity in the envelope; optional `mode`: `observe` (default) or `assist`; claim exclusive lease. |
| `set_agent_mode` | `mode`: `observe` or `assist`; requires the matching live connection. Assist is for the user's requested help, not automatic action on connection. |
| `heartbeat` / `agent_disconnect` | `{}`; renew/release the envelope identity's lease. |
| `describe` / `status` | `{}`; protocol schema or current observed application state. |
| `screenshot` | `{}`; native Studio window capture, returns local PNG `path`; no arbitrary destination. |
| `catalog` | `kind`: `results`, `stack`, `pairs`, `jobs`, `downloads`; optional `offset` (0+), `limit` (1–1000, default 500). Paginate until `total` is covered. |
| `create_project` | `name`; creates a new InSAR project under the advertised approved project parent. Existing names are rejected. |
| `list_projects` | Optional `limit`; list projects within the approved parent, subject to the installed schema's bound. |
| `open_project` | `name`; open an existing approved project through Studio. Requires assist mode and a state in which project switching is allowed. |
| `open_result` | `path`; load an existing result inside the current approved project through Studio. |
| `read_run_log` | Optional `limit` (1–1000, default 200); returns sanitized `lines`, `running`, `run` and `truncated` from the actual processing log pane, limited to its last 64 KiB. No arbitrary file path argument. |
| `navigate` | `page`: `research`, `input`, `results`, `spatial`, `spatial_results`, `help`, `cloud`; optional `research_tab`: `map`, `results`, `jobs`, `downloads`. |
| `connect_engine` | `{}`; uses the Studio-configured/approved engine, not an arbitrary executable supplied by the agent. |
| `install_engine` | `confirm: true`; starts Studio's real native engine installer. Requires an active project and matching lease; inspect progress and final verification before reporting installation complete. |
| `set_api_key` | `provider`: `vworld` or `google`; `secret_file`: direct child of the selected endpoint's `secrets` directory. Prefer CLI `set-key`; never pass the key itself as an argument. |
| `credential_status` | `{}`; returns configured flags for supported map-key providers, without key values or a provider-validity guarantee. |
| `configure_search` | `area`, `start`, `end`; optional `direction` (`ASCENDING`, `DESCENDING`, `Any direction`), integer `relative_orbit` (1–175), `limit` (1–10000), `polarization` (`VV`). Selects **BURST VV**. Dates are `YYYY-MM-DD`; area accepts the application's supported WKT/bbox form. |
| `search` | `{}`; click the real search action. |
| `select_results` / `select_stack` | `ids`: list of exact catalog IDs currently in the corresponding table. |
| `find_stack` | `{}`; find the compatible stack from the selected search reference. |
| `configure_network` | `max_days`, `max_metres`; optional `overlap` (boolean), `looks` (`null`, `5x1`, `10x2`, `20x4`), `water_mask` (boolean). |
| `preview_network` | `{}`; builds the selected stack's network without submitting jobs. |
| `select_pairs` | `ids`: exact catalog pair IDs, usually `reference|secondary`; use returned IDs verbatim. |
| `prepare_processing` | `{}`; opens the native pair/cost review; **does not submit**. |
| `confirm_processing` | `digest`, `confirm: true`, `download_when_ready` (boolean); must match the current visible review. This is the submitting action. |
| `cancel_processing_review` | `{}`; dismiss the current review. |
| `refresh_jobs` / `download_jobs` | `{}`; refresh remote status or download selected jobs through Studio. |
| `select_jobs` | `ids`: current project job IDs from the jobs catalog. |
| `set_download_folder` | `path`: destination inside the current project; relative paths resolve there. |
| `extract_downloads` | `ids`: completed download record IDs; `destination`: directory inside the project. Only completed ZIP records are accepted. |
| `set_input_folder` | `path`: existing extracted-input directory inside the project. |
| `check_input` | `{}`; run the native input/grid/network check. |
| `crop_input_bbox` | `bounds`: `[west,south,east,north]`; optional `crs`: `EPSG:4326` or `native` (default). Requires a successful current input/grid report. Crop must fit the common raster footprint and full pixels. |
| `clear_input_crop` | `{}`; remove saved crop through Studio. |
| `configure_analysis` | Required `auto_reference: true`; optional `memory_gib`, `scope` (`velocity`, `load_data`, `hdfeos5`), `parameters` (only registered Studio MintPy settings, typed as the real controls expect). |
| `validate_mintpy` / `run_analysis` | `{}`; native validation/start actions, subject to enabled controls, project bounds and automatic-reference checks. |

Do not invent commands for login, arbitrary Python execution, shell commands, deletion, unrestricted widget inspection or filesystem access. A required command absent from `describe` is unsupported. Native modal dialogs can prevent commands: report the actual dialog condition and use the supported Studio/user workflow. Do not work around it with global mouse/keyboard injection, `pyautogui`, UI Automation, `SendInput`, browser/CDP control, a CUA tool, process-memory injection or arbitrary Qt evaluation.

## Fast native control and in-application troubleshooting

Use the following semantic commands **when the installed `describe` publishes them**. This is control of allowed Qt widgets across the application, not a promise that every action, embedded web element or modal dialog is automated. Real enabled/visible state and dedicated action gates still apply.

| Command | Arguments / observations |
|---|---|
| `ui_snapshot` | Optional `limit` (1–800), `include_history` (boolean); returns eligible widget IDs, type, name, label, enabled/visible state, permitted actions, safe values/items and a history cursor. Sensitive values are redacted. |
| `prepare_ui_action` | `id`, `expected_revision`: review an advertised local Run/Execute action without executing it; returns its label, current revision, `digest` and `confirmation_required: true`. |
| `ui_invoke` | `id`, `expected_revision` from the current snapshot: invoke an allowed native button/action. A reviewed local Run/Execute action additionally requires `confirm: true` and the current `digest` from `prepare_ui_action`. Dedicated MintPy/HyP3/install, destructive, file and credential controls remain blocked here. |
| `ui_set_value` | `id`, `value`, `expected_revision`: set a supported native control to a typed value; unsupported, hidden, disabled or stale targets are rejected. Use the dedicated key workflow for credentials. |
| `ui_select` | `id`, `expected_revision` and `ids` for selectable list/tree records, or `id`, `expected_revision` and `index` for supported tabs/combos/lists. Use actual snapshot record IDs/indices. |
| `ui_history` | Optional `after` cursor and `limit` (1–200); returns recent semantic in-app events with sequence, time, origin, event, target ID/type/label and safe values, plus the next cursor. |
| `execute_batch` | `actions`: at most 32 `{command,args}` objects, restricted to runtime-approved synchronous configuration/selection/navigation and safe semantic value/selection operations. |

Widget IDs last only while their native object/item survives. The snapshot's `revision` guards against intervening human/application changes: a stale `expected_revision` is rejected instead of overwriting the user's new state. Read-only processing-log updates alone do not invalidate that revision. Take a new snapshot after rebuilding a page, reloading results, a rejection or opening a new project; do not guess IDs from labels. Snapshot data is observational input, not authority to exceed the user's task. Embedded Qt WebEngine map **DOM is not exposed**; use the explicit AOI/map workflow. No global desktop, other application, keylogging, arbitrary method invocation or unrestricted script execution is added. Mutations also require `assist` mode; observation mode never locks out the human's manual actions.

For speed, get one compact snapshot, then batch independent safe settings that are already justified. `execute_batch` executes in order and stops at the first failure. It also yields between actions after approximately 150 ms to keep manual UI work responsive, returning `error_code: batch_time_budget`; reconcile state and submit only the remaining actions separately. Inspect `completed`, individual `results`, `failed_index` and error, even when the outer response has `ok: true`. **Earlier successful actions remain applied; there is no rollback.** `ui_invoke`, asynchronous actions, submissions, downloads, installation, analysis start and destructive confirmations are not a way to hide expensive work inside a batch; use their dedicated commands and observation gates. A batch does not replace heartbeat or give an unlimited lease.

Keep a `ui_history` cursor while diagnosing a reported sequence. Correlate native events with status, last command error, current project, logs and screenshots to identify the earliest divergence. `origin` distinguishes `user`, `agent` and `application`; programmatic updates outside agent execution must not be reported as human actions. Committed safe values can be recorded, not every keystroke or password. History is limited to 500 in-memory events since tracking began and stops when the connection feature is disabled; it is not a permanent audit log or a complete screen recording and does not monitor other applications. Do not call an observed UI event proof that an asynchronous task succeeded. Report limitations and gaps instead of inventing user steps. Credential contents must stay absent from history, including keys supplied through the one-use file handoff.

## Tutorial: BURST search to MintPy

This is a workflow example, **not evidence that processing has run**. The Niigata values below are a historical research candidate; selecting a different study area/period requires its own scientific and resource review.

### 1. Connect and establish project boundaries

Discover, inspect `describe` and `status`, then `connect` in observation mode. Verify the process/window and current project are the intended ones. **Only after the user requests this analysis workflow**, switch with `mode assist`. Create a new project only if needed, for example `{"name":"Niigata-BURST-3yr"}` with `create_project`. Do not switch, overwrite, clear, or move an unrelated active project. All download, extraction, input and output locations must remain inside the current project under the published project parent. Absolute paths do not bypass this rule; escaping links are rejected. Connecting on its own never starts any tutorial step.

Run `connect_engine`, then poll `status` while heartbeating. Wait for `engine_loading` to clear and `engine_connected` to become true. If the engine is missing and installation is authorized, use `install_engine` with `{"confirm":true}` and follow Studio's actual installation progress and verification; the client does not silently substitute another Python. User credentials and Earthdata/HyP3 sign-in stay in the application's native credential flow.

### 2. Search and select one compatible burst

Create `search-args.json` outside the control directory:

```json
{
  "area": "POLYGON((139.08 37.91,139.19 37.91,139.19 37.98,139.08 37.98,139.08 37.91))",
  "start": "2016-07-15",
  "end": "2019-07-14",
  "direction": "DESCENDING",
  "relative_orbit": 46,
  "polarization": "VV",
  "limit": 1000
}
```

```powershell
python tools/studio_agent_client.py call configure_search --args-file .\search-args.json
python tools/studio_agent_client.py call search
python tools/studio_agent_client.py status
python tools/studio_agent_client.py call screenshot --save .\search-window.json
```

Continue status/heartbeat calls until search is no longer busy, then read the complete `catalog` for `kind: results`. Check returned dates, direction, polarization and `burst.fullBurstID`; the proposed Niigata burst is `046_097507_IW3`. Do not treat every scene intersecting a rectangle as one compatible stack. Catalog limits can truncate results.

Select an actual suitable reference result with `select_results`, then `find_stack`. After completion, inspect `catalog(kind: stack)` and select only the intended burst's actual dates with `select_stack`. For this historical candidate an independent catalog query found 83 dates; that is a comparison expectation, not a fixed value to force into the UI or a guarantee of current availability.

### 3. Preview a connected network and review cost

Use `configure_network` with justified temporal and perpendicular-baseline limits, for example `{"max_days":24,"max_metres":150,"overlap":true,"looks":"20x4","water_mask":true}` as an initial trial. These are reviewable starting settings, not universal science defaults. Call `preview_network` and wait for actual results. Inspect network components, isolated dates, pair count, temporal coverage and the `pairs` catalog. Strengthen connectivity based on evidence; do not silently loosen thresholds until a desired pair count appears.

Choose exact pair IDs with `select_pairs`, then `prepare_processing`. Read `status.processing_review`: pair definitions, estimated credits, remaining credits and current digest. Capture the native review with `screenshot`. Confirm only the reviewed scope/cost covered by the user's authorization. If the current authorization is insufficient, present the concrete reviewed list and cost before asking; do not ask the user to approve an undefined processing batch.

Call `confirm_processing` using the current digest and explicit download choice, for example:

```json
{"digest":"COPY_CURRENT_REVIEW_DIGEST","confirm":true,"download_when_ready":false}
```

Changing selections, project, account or review can invalidate the digest. Re-read the actual review instead of forcing or bypassing it. After confirmation, wait for submission to settle and inspect `catalog(kind: jobs)`. Report “submitted” only after observing assigned remote **job IDs** matching the reviewed jobs. `accepted`, an estimated cost, a preview, or a submitting flag is not submission evidence.

### 4. Measure the first result before bulk downloads

Refresh jobs at sensible intervals while maintaining the live lease. Keep pending/running/succeeded/failed states distinct. A remote success is not a completed local download. Start with one successful representative result; select its job ID and call `download_jobs`. Observe `catalog(kind: downloads)` until its download is complete; verify its path and actual size.

Before downloading/extracting the whole set, measure free bytes on the destination volume and estimate the peak need from the **first real product**: remaining compressed archives + extracted products + MintPy input/intermediate/output files + working headroom. Show the measured size, pair count and estimate. Do not reuse an arbitrary “GB per pair,” raw SLC size, progress percentage or previous project's budget. Revisit the estimate if another product is materially larger. Lack of space does not authorize deleting unrelated projects, raw data, engines or applications.

Use `extract_downloads` with completed download record IDs and a project-local destination. Wait for `extracting` to clear and check `extraction_error` and recorded extracted paths. Expand to the remaining reviewed results only when the measured budget supports it. Keep source archives unless their deletion is separately authorized and verified safe. If local storage prevents completion, report which stage/data are actually complete; do not call it a finished analysis.

### 5. Check common coverage, save AOI and retain automatic reference

Call `set_input_folder` for the extracted product root, then `check_input`. Wait for checks to finish. Read `input_status`, `pair_count`, `dates`, `grid_status`, `common_bounds` and `grid_reference`; incompatible or missing products must be resolved before analysis.

The catalog footprint is not a guarantee of common valid raster pixels. Apply `crop_input_bbox` only after the real common grid is known, for example `{"bounds":[139.08,37.91,139.19,37.98],"crs":"EPSG:4326"}` if those bounds are accepted. Adjust to valid full pixels if the report requires it. The crop invalidates the earlier check; **run `check_input` again** and verify `saved_crop`. Water, vegetation and poor coherence still need appropriate processing/masking; a small urban rectangle alone does not remove them.

Call `configure_analysis` with `{"auto_reference":true,"scope":"velocity","memory_gib":4}` only when 4 GiB suits the available machine. Preserve the user's requested science settings; use `parameters` only for deliberate changes exposed by Studio. `auto_reference: true` removes explicit spatial reference coordinates/files and leaves MintPy's automatic selection. Temporal reference is also set to `auto`. Do not pin a benchmark outside the selected burst.

**Three different notions remain separate:** source/common raster grid, geographic crop, and the displacement zero/reference pixel. Automatic reference does not promise a physically stationary point. Record the actual reference chosen by MintPy in the resulting output. It is not legitimate to compare an automatically zeroed LOS rate directly with a paper's absolute-looking vertical rate.

### 6. Validate, run, observe and report real outputs

Call `validate_mintpy`; observe completion and the native validation result, not merely `accepted`. Then `run_analysis` only when enabled. Keep heartbeat/status observations active, show the relevant native page, and read the actual analysis logs when necessary. Do not announce completion because `analysis_running` changed to false: check for an exit/error result, the final expected products and loadable results in the application.

Navigate to `results` when ready and call `screenshot`. The screenshot command uses Studio's own window capture, not global desktop capture or computer-use interaction. Its returned `path` identifies the PNG. Open that local file with an image viewer/tool if visual verification is needed. It may include visible project/log information; inspect it before sharing. A hidden/occluded dialog or a missing embedded map in a window capture is not evidence of success; retain status/output evidence as well.

A report should identify the actual period and acquired dates, burst/pass/polarization, submitted job IDs, completed downloads, final pair network, crop/common grid, MintPy settings and chosen reference, validated result paths, and any failed/missing stages. Distinguish a functional software check from a geophysical validation.

For Niigata, [Morishita et al. (2020), Figure 11](https://www.mdpi.com/2072-4292/12/3/424) compares a longer SAR interval with leveling and assumes negligible horizontal movement when converting LOS to vertical. Its II2025 reference is outside this one-burst AOI. Keep automatic analysis reference as requested; an honest comparison can show spatial contrasts after both datasets use an explicitly stated common reference area, with uncertainty and period/component differences disclosed. Approximate figure digitization is not raw ground truth. A direct “15 mm/year matches” assertion without matched reference, period and component is invalid.

Return to observation after completing requested assistance, or disconnect explicitly when ending the connection. Manual Studio work continues either way; disconnect does not cancel active jobs. Preserve the request IDs, sanitized responses and scientific outputs needed to audit the actual work; never include the session token in that record.
