# Agent Zero plugin review

Reviewed for Nink Inc. against the Plugin Hub catalog that Agent Zero v2.15 downloads
(`https://github.com/agent0ai/a0-plugins/releases/download/generated-index/index.json`).
The index was fetched at 2026-11-04T18:36:39Z and listed 229 plugins. Plugin code was not executed.

## Method

Each catalog commit was fetched with `git fetch --depth 1` of that commit and checked out
detached. No plugin install hook was run. Executable files (`.py`, `.js`, `.mjs`, `.html`, `.sh`, `.css`)
were read for network calls, shell or subprocess use, `eval`/`exec`, credential reads, and
runtime downloads. `re.compile` matches were ignored. Plugins whose non-test code downloads
and runs something, plugins with a minified application bundle, and trees of 400 files or more
are BLOCK. A plugin with no commit in the catalog, or whose commit could not be fetched, is BLOCK.
A JavaScript file with a line over 2000 characters is BLOCK. A requirements line that is not
pinned with `==` is ALLOW-WITH-NOTE. No vulnerability database was queried.
Everything else with a visible network, shell, or credential use is ALLOW-WITH-NOTE. The rest are ALLOW.

The hash is SHA-256 over one line per file, `<file sha256>  <sorted path>\n`, skipping `.git`,
`__pycache__`, `.cache`, `node_modules`, and `.pyc`.

Counts: ALLOW 46, ALLOW-WITH-NOTE 156, BLOCK 27.

## Top risks

- `tailscale_manager` pipes `https://tailscale.com/install.sh` into a shell.
- `sem_review_loop` downloads a release binary from GitHub and executes it.
- Several plugins (`db_hub`, `droidclaw`, `dspy_rlm`, `channels_provider`, `graphify`, and others) run `pip` or `uv` at install or on first use.
- `pascal_editor` ships a minified Next.js bundle and `exec()`s its own proxy source.
- `whatsapp_automation` instructs Chrome to start with `--no-sandbox` against web.whatsapp.com.
- Four catalog entries have no commit (`agentevolver_self_improvement`, `code_intelligence`, `tiny_router`, `xiaomi_provider`). `commands` and `context_doctor` did not fetch.

## Plugins

| Plugin | Version | Verdict | Reason |
| --- | --- | --- | --- |
| `a0_agent_skills` | 0.4.0 | ALLOW-WITH-NOTE | files at tests/test_enforcement_language.py:45 |
| `a0_bots` | 1.2.1 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `a0_browser_use` | 1.0.0 | ALLOW-WITH-NOTE | shell at hooks.py:5; net at tools/browser_agent.py:87 |
| `a0_carbon_theme` | 1.1.0 | ALLOW-WITH-NOTE | shell at scripts/validate_plugin.py:4 |
| `a0_cline_pass` | 0.3.1 | ALLOW-WITH-NOTE | net at api/models.py:3; hosts api.cline.bot |
| `a0_cognee` | 1.5.0 | ALLOW-WITH-NOTE | shell at execute.py:1; secret at helpers/cognee_helper.py:124; net at execute.py:10; hosts www.cognee.ai, 192.168.1.100; Unpinned dependency `aiohttp>=3.9.0` in requirements.txt. |
| `a0_fauxplexica` | 0.2.1 | ALLOW-WITH-NOTE | secret at helpers/api_embedder.py:72; net at helpers/api_embedder.py:13; hosts searx.test, b.test, foo.bar, a.com; Unpinned dependency `asteval` in requirements.txt. |
| `a0_hindsight` | 2.5.7 | BLOCK | execute.py runs pip install. |
| `a0_hyperagents` | 0.1.0 | ALLOW-WITH-NOTE | shell at helpers/common.py:6; secret at helpers/patch_service.py:13 |
| `a0_layouts` | 1.0.2 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `a0_lemonade` | 0.1.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `a0_llm_api_visor` | 0.3.1 | ALLOW-WITH-NOTE | secret at test_dashboard.py:19; net at test_dashboard.py:48; hosts api.agent-zero.ai, untrusted.invalid, tapi.agent-zero.ai, www.agent-zero.ai |
| `a0_localai` | 0.1.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `a0_opencode_go` | 0.1.4 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `a0_openrouter` | 2.0.0 | ALLOW-WITH-NOTE | net at helpers/openrouter_client.py:4; hosts openrouter.ai, agent-zero.ai |
| `a0_parallel_watchdog` | 0.3.1 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `a0_playwright_cli` | 1.3.0 | ALLOW-WITH-NOTE | shell at initialize.py:14; secret at helpers/playwright_cli_backend.py:207; net at webui/config.html:91 |
| `a0_reasoning_effort` | 0.4.3 | ALLOW-WITH-NOTE | secret at helpers/reasoning_effort.py:181; net at helpers/reasoning_effort.py:6 |
| `a0_reranker` | 1.0.2 | ALLOW-WITH-NOTE | net at helpers/reranker.py:28 |
| `a0_skill_creator` | 0.1.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `a0_superordinates` | 4.4.0 | ALLOW-WITH-NOTE | net at extensions/webui/chat-input-bottom-actions-end/inheritance-button.html:20; files at api/all_chats.py:27; hosts www.w3.org, neurocis.ai |
| `a0_swarm` | 2.0.0 | ALLOW-WITH-NOTE | shell at helpers/workspace.py:35; secret at hooks.py:70; net at api/swarm_discover_docker.py:76; files at helpers/workspace.py:291 |
| `a0_transcribbler` | 2.0.0 | ALLOW-WITH-NOTE | shell at hooks.py:9; net at helpers/transcriber.py:14; files at helpers/transcriber.py:518 |
| `a0_vision_fallback` | 1.0.0 | ALLOW-WITH-NOTE | secret at helpers/vision_describe.py:38; net at helpers/vision_describe.py:133; hosts ollama.com, custom-endpoint.com |
| `a0_worktree` | 1.3.1 | ALLOW-WITH-NOTE | shell at helpers/worktree.py:20; secret at helpers/worktree.py:65; files at helpers/maintenance.py:234 |
| `a0hindsight` | 0.4.1 | ALLOW-WITH-NOTE | secret at execute.py:68; net at execute.py:91; files at helpers/repo_tags.py:77 |
| `a2a_async` | 0.1.2 | ALLOW-WITH-NOTE | shell at tests/e2e_local.py:9; secret at helpers/cancel.py:51; net at hooks.py:4 |
| `a2t` | 2.1.0 | ALLOW-WITH-NOTE | shell at hooks.py:7; secret at api/test_connection.py:19; net at webui/config.html:68; files at helpers/handler.py:184; hosts t.me, yourdomain.com; Unpinned dependency `aiogram>=3.15.0` in requirements.txt. |
| `a2ui_zero` | 0.3.1 | ALLOW-WITH-NOTE | secret at tests/renderer.test.mjs:25; net at helpers/protocol.py:80; hosts a2ui.org, a2ui.invalid |
| `agent_browser` | 1.0.0 | ALLOW-WITH-NOTE | shell at execute.py:2; secret at tools/agent_browser_open.py:15; net at tools/agent_browser_open.py:11 |
| `agent_guild_preflight` | 0.1.0 | ALLOW-WITH-NOTE | secret at release-support/native-tests/tests/conftest.py:26; net at helpers/guard.py:15; hosts agent-guild-5d5r.onrender.com, 127.1, 10.0.0.5, localhost. |
| `agent_harness` | 2.0.1 | ALLOW-WITH-NOTE | dl at tests/test_guardrails.py:43; secret at tests/support.py:13 |
| `agentevolver_self_improvement` | — | BLOCK | The catalog entry has no commit, so it cannot be pinned. |
| `agentmail` | 1.2.0 | ALLOW-WITH-NOTE | shell at execute.py:2; secret at helpers/agentmail_client.py:11; net at helpers/agentmail_client.py:10; files at api/process_email.py:107; hosts api.agentmail.to |
| `agentmemory` | 0.5.0 | ALLOW-WITH-NOTE | shell at helpers/server_manager.py:13; secret at api/passthrough.py:122; net at execute.py:23; hosts llm.agent-zero.ai |
| `agui_provider` | 0.1.0 | ALLOW-WITH-NOTE | dl at extensions/python/message_loop_start/_01_agui_deps.py:53; shell at extensions/python/message_loop_start/_01_agui_deps.py:2; secret at agui_helpers/agui_server.py:45; net at agui_helpers/agui_server.py:4 |
| `anonrouter_provider` | 1.0.0 | ALLOW-WITH-NOTE | net at tests/test_plugin_contract.py:27; hosts api.anonrouter.ai |
| `api_rotation_by_kame` | 1.8.3.1 | ALLOW-WITH-NOTE | dl at tests/run_all.py:14; eval at tests/test_v1_8_2_9_aux_budget.py:254; shell at tests/run_all.py:28; secret at kame_engine.py:1489; net at kame_engine.py:1044; files at tests/test_a0_compat.py:333; hosts github.com, generativelanguage.googleapis.com, api.openai.com, us-central1-aiplatform.googleapis.com; Unpinned dependency `langchain-core<0.4` in tests/requirements.txt. |
| `apu_governor` | 2.0.0 | ALLOW-WITH-NOTE | net at extensions/webui/chat-input-bottom-actions-end/apu-wake-button.html:56; hosts www.w3.org |
| `archify` | 1.0.0 | BLOCK | runtime/archify/renderers/shared/generated-validators.mjs has a line over 2000 characters (minified or packed), so the tree cannot be line-reviewed. |
| `argus` | 0.1.0 | ALLOW-WITH-NOTE | shell at helpers/argus.py:5; secret at helpers/argus.py:130; net at helpers/argus.py:25; hosts api.github.com, github.com |
| `ask_user_question` | 1.0.2 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `atlassian` | 1.0.0 | ALLOW-WITH-NOTE | secret at helpers/api.py:16; net at helpers/api.py:17 |
| `attachment_preview` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `aura_plugin` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `auto_save_memory` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `autodream` | 1.0.7 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `autonomous_growth_engine` | 1.0.0 | ALLOW-WITH-NOTE | files at helpers/growth_io.py:120 |
| `autoresearch` | 1.0.0 | ALLOW-WITH-NOTE | shell at helpers/state.py:4 |
| `background_changer` | 1.0.0 | ALLOW-WITH-NOTE | net at webui/bg-store.js:30; hosts www.w3.org |
| `bell_notification` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `benchmark_projects` | 1.0.0 | ALLOW-WITH-NOTE | shell at benchmarks/project_b/evaluators/git_project.py:3; files at benchmarks/project_b/initializers/git_project.py:22 |
| `beta_testing_hub` | 1.0.0 | ALLOW-WITH-NOTE | net at webui/beta-hub-store.js:8; hosts myapp.com |
| `bluesky` | 1.1.0 | ALLOW-WITH-NOTE | dl at tests/automated_hv.sh:58; shell at hooks.py:7; secret at helpers/bluesky_auth.py:134; net at initialize.py:37; hosts bsky.social, public.api.bsky.app., not-an-at-uri.com, github.com |
| `bmad_method` | 1.3.0 | BLOCK | 1188 files. Too large to pin as line-reviewed. |
| `browser_model_override` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `browser_session_sync` | 1.4.2 | ALLOW-WITH-NOTE | secret at helpers/session_sync.py:925; net at tests/test_native_persistence.py:43; hosts fixture.test, native.test, other.test, ctx.test |
| `camofox_browser` | 1.3.0 | ALLOW-WITH-NOTE | dl at execute.py:126; shell at execute.py:9; secret at execute.py:297; net at execute.py:190; hosts github.com, www.w3.org |
| `caveman` | 0.5.4 | BLOCK | install.py and headroom_setup.py run pip install. |
| `channels_provider` | 0.1.0 | BLOCK | extensions/python/message_loop_start/_01_channels_deps.py runs pip install when a message arrives. |
| `chat_archive` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `chat_comments` | 0.1.2 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `chat_export` | 1.0.0 | ALLOW-WITH-NOTE | shell at api/export_chat.py:7; net at extensions/webui/chat-input-bottom-actions-start/export-button.html:20; hosts www.w3.org |
| `chat_jumper` | 0.1.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `chat_rename` | 1.1.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `chat_search` | 1.0.0 | ALLOW-WITH-NOTE | files at helpers/search.py:145 |
| `chat_sort_recent` | 1.1.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `chat_status_lights` | 0.1.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `chat_status_marklet` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `ciq_audit_trail` | 1.0.0 | ALLOW-WITH-NOTE | net at webui/audit-store.js:127 |
| `claude_tool_bridge` | 0.3.0 | ALLOW-WITH-NOTE | net at helpers/bridge.py:1 |
| `clawprint` | 0.1.0 | ALLOW-WITH-NOTE | secret at helpers/client.py:39; net at helpers/client.py:9; hosts clawprint.org |
| `clock_24h` | 1.1.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `code_intelligence` | — | BLOCK | The catalog entry has no commit, so it cannot be pinned. |
| `command_palette` | 1.1.0 | ALLOW-WITH-NOTE | secret at webui/command-palette-store.js:179 |
| `commands` | 0.5.0 | BLOCK | The pinned commit 6958c0e3628d24553b9d53206e0ad628a9ec8857 could not be fetched. |
| `compound_engineering` | 3.22.4 | BLOCK | 402 files. Too large to pin as line-reviewed. |
| `context_doctor` | 1.2.0 | BLOCK | The pinned commit 61bcd0c5c8723c528f1a7c1b43de5724d93dc833 could not be fetched. |
| `context_engine` | 1.0.0 | BLOCK | execute.py runs pip install. |
| `context_indicator` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `custom_providers` | 1.0.4 | ALLOW-WITH-NOTE | secret at api/custom_providers.py:101; net at api/custom_providers.py:225; files at api/custom_providers.py:59; hosts nano-gpt.com |
| `custom_space_agent_url` | 1.2.0 | ALLOW-WITH-NOTE | secret at hooks.py:46; net at hooks.py:7; files at hooks.py:24; hosts space-agent.ai |
| `db_hub` | 1.1.0 | BLOCK | helpers/bootstrap.py runs pip install --target. |
| `deepseek_credit_monitor` | 0.1.0 | ALLOW-WITH-NOTE | secret at helpers/state.py:99; net at hooks.py:102; hosts api-docs.deepseek.com, api.deepseek.com, platform.deepseek.com |
| `diff_visualizer` | 0.1.4 | ALLOW-WITH-NOTE | secret at tests/conftest.py:35; net at extensions/webui/sidebar-end/diff-renderer.html:11; hosts cdn.jsdelivr.net |
| `discord_a0` | 1.2.0 | ALLOW-WITH-NOTE | dl at tests/regression_test.sh:54; shell at hooks.py:8; secret at hooks.py:137; net at initialize.py:34; hosts discord.com, github.com |
| `docker_terminal` | 1.4.4 | ALLOW-WITH-NOTE | shell at helpers/session_runtime.py:15; secret at helpers/session_runtime.py:91; net at helpers/session_runtime.py:624; hosts cdn.jsdelivr.net, www.w3.org |
| `doom_player` | 1.0.0 | ALLOW-WITH-NOTE | dl at execute.py:15; net at execute.py:6; hosts cdn.dos.zone, v8.js-dos.com |
| `droidclaw` | 1.0.0 | BLOCK | helpers/dependencies.py runs uv pip install. |
| `dspy_rlm` | 2.3.1 | BLOCK | helpers/dependencies.py runs uv pip install of a lockfile. |
| `email_companion` | 0.4.0 | ALLOW-WITH-NOTE | shell at hooks.py:2; secret at scripts/himalaya_wrapper.py:29; net at tests/test_himalaya_wrapper.py:195 |
| `evtc_voice_transcriber` | 0.1.0 | ALLOW-WITH-NOTE | shell at hooks.py:5; secret at tests/test_api_client.py:132; net at helpers/api_client.py:130; hosts 10.116.2.56 |
| `eye_comfort` | 1.0.0 | ALLOW-WITH-NOTE | net at webui/eye-comfort-store.js:90 |
| `facebook` | 1.1.0 | ALLOW-WITH-NOTE | dl at tests/automated_hv.sh:59; shell at hooks.py:7; secret at helpers/facebook_auth.py:96; net at initialize.py:37; hosts graph.facebook.com, facebook.com, github.com, developers.facebook.com |
| `favorite_chats` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `file_browser_ftps` | 0.1.1 | ALLOW-WITH-NOTE | shell at test_transport.py:7; secret at test_transport.py:72 |
| `file_browser_s3` | 0.1.1 | ALLOW-WITH-NOTE | shell at hooks.py:2; secret at backend.py:46; net at test_transport.py:56 |
| `file_browser_smb` | 0.1.1 | ALLOW-WITH-NOTE | shell at hooks.py:2; secret at backend.py:42; files at backend.py:89 |
| `file_browser_ssh` | 0.1.1 | ALLOW-WITH-NOTE | shell at backend.py:9; secret at backend.py:97 |
| `file_browser_webdav` | 0.1.1 | ALLOW-WITH-NOTE | shell at hooks.py:2; secret at test_transport.py:76; net at backend.py:1 |
| `file_finder` | 0.1.0 | ALLOW-WITH-NOTE | api/file_search.py:73 walks a directory and refuses paths outside /a0/. |
| `fish_audio` | 1.0.0 | ALLOW-WITH-NOTE | secret at helpers/client.py:92; net at helpers/client.py:10; hosts api.fish.audio, fish.audio |
| `front_back_burner` | 1.0.0 | ALLOW-WITH-NOTE | net at webui/burner_store.js:27 |
| `fxmacrodata` | 0.2.0 | ALLOW-WITH-NOTE | shell at tests/test_native.py:152; secret at helpers/native.py:24; net at tests/test_native.py:28; hosts fxmacrodata.com, api.fxmacrodata.com, mcp.fxmacrodata.com, github.com |
| `ghost_judge` | 1.0.0 | ALLOW-WITH-NOTE | secret at helpers/judge_client.py:57; net at helpers/judge_client.py:9; hosts openrouter.ai, ghost.legacy-compass.net |
| `github` | 1.5.7 | ALLOW-WITH-NOTE | shell at helpers/gh_setup.py:30; secret at helpers/gh_setup.py:62; net at helpers/gh_setup.py:32; hosts github.com.helper, api.github.com, github.com, discord.com |
| `gitnexus` | 1.2.19 | ALLOW-WITH-NOTE | shell at helpers/reindex.py:26; secret at helpers/reindex.py:50; net at helpers/screencast.py:28 |
| `gliner2` | 2.0.0 | ALLOW-WITH-NOTE | shell at hooks.py:5; secret at helpers/gliner2_client.py:66; net at tests/test_client.py:54 |
| `google` | 1.1.0 | ALLOW-WITH-NOTE | dl at tests/regression_test.sh:53; shell at hooks.py:7; secret at tests/regression_test.sh:49; net at helpers/google_auth.py:64; hosts www.googleapis.com, github.com |
| `graph_memory` | 2.0.0 | ALLOW-WITH-NOTE | secret at helpers/entity_validator.py:120; net at tools/graph_backfill.py:86; files at helpers/graph_db.py:84; hosts 192.168.1.250 |
| `graphify` | 0.1.0 | BLOCK | helpers/dependencies.py runs pip install. |
| `guard_system` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `headroom_compress` | 1.0.0 | ALLOW-WITH-NOTE | dl at extensions/python/_functions/agent/Agent/prepare_prompt/end/_10_compress.py:246; shell at execute.py:8; net at webui/headroom-store.js:24 |
| `heartbeat` | 1.0.0 | ALLOW-WITH-NOTE | secret at helpers/constants.py:5 |
| `honcho` | 2.0.0-beta.2 | ALLOW-WITH-NOTE | shell at hooks.py:7; secret at helpers/honcho_helper.py:290; net at api/honcho_status.py:8; hosts api.honcho.dev, mcp.honcho.dev, honcho.local, honcho.internal; Unpinned dependency `honcho-ai>=2.4.0,<3` in requirements.txt. |
| `human_approval_gate` | 0.1.0 | ALLOW-WITH-NOTE | dl at helpers/detector.py:129 |
| `human_in_the_loop` | 1.0.0 | ALLOW-WITH-NOTE | net at webui/hitl_store.js:46 |
| `inception_provider` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `instagram` | 1.1.0 | ALLOW-WITH-NOTE | dl at tests/automated_hv.sh:59; shell at hooks.py:7; secret at api/instagram_config_api.py:57; net at initialize.py:37; files at tests/regression_test.sh:516; hosts graph.facebook.com, graph.instagram.com, instagram.com, www.instagram.com |
| `jev_router` | 0.7.14 | ALLOW-WITH-NOTE | shell at hooks.py:9; secret at helpers/jev.py:12; net at tests/test_reasoning_effort_wiring.py:60; hosts console.typesafe.ai |
| `karpathy_guidelines` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `kilo_code_gateway` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `kimi_code` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `knowledge_upload` | 1.0.0 | ALLOW-WITH-NOTE | net at extensions/webui/chat-input-bottom-actions-end/knowledge-button.html:10; hosts www.w3.org |
| `kokoro_onnx_tts` | 0.1.0 | ALLOW-WITH-NOTE | shell at execute.py:5; net at helpers/runtime.py:12; hosts huggingface.co; Unpinned dependency `kokoro-onnx>=0.5.0` in requirements.txt. |
| `kurultai_people` | 1.2.0 | ALLOW-WITH-NOTE | secret at helpers/client.py:31; net at helpers/http_util.py:8 |
| `ladybug_memory` | 0.1.0 | ALLOW-WITH-NOTE | dl at helpers/ladybug_memory.py:86; shell at hooks.py:6; net at webui/ladybug-memory-dashboard-store.js:13; hosts esm.sh |
| `langextract` | 0.2.0 | BLOCK | install.sh runs pip install langextract. |
| `langfuse_observability` | 1.0.0 | ALLOW-WITH-NOTE | shell at langfuse_helpers/langfuse_helper.py:5; secret at langfuse_helpers/langfuse_helper.py:83; net at api/langfuse_test.py:21; hosts us.cloud.langfuse.com, cdn.jsdelivr.net; Unpinned dependency `langfuse` in requirements.txt. |
| `linear` | 1.1.0 | ALLOW-WITH-NOTE | secret at helpers/linear_client.py:20; net at helpers/linear_client.py:1; hosts api.linear.app, linear.app |
| `linkedin` | 0.2.3 | ALLOW-WITH-NOTE | shell at helpers/image_convert.py:5; secret at helpers/linkedin_auth.py:57; net at helpers/config.py:18; hosts api.linkedin.com |
| `llm_cost_tracker` | 0.4.0 | ALLOW-WITH-NOTE | net at tests/test_core.py:93; hosts openrouter.ai, api.z.ai, api.openai.com |
| `markdown_memory` | 1.2.4 | ALLOW-WITH-NOTE | secret at helpers/search.py:27; net at helpers/search.py:13; hosts ollama.ollama.svc.cluster.local |
| `matrix_chat` | 1.0.0 | ALLOW-WITH-NOTE | shell at hooks.py:8; secret at api/matrix_bridge_api.py:56; net at initialize.py:37; hosts matrix.org; Unpinned dependency `matrix-nio>=0.24.0` in requirements.txt. |
| `mattpocock_skills` | 1.0.0 | ALLOW-WITH-NOTE | shell at helpers/upstream.py:15; secret at helpers/upstream.py:71; net at helpers/upstream.py:27; hosts github.com |
| `mcp2cli` | 1.1.0 | BLOCK | execute.py runs pip install. |
| `mcp_agent_access` | 1.0.1 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `mech_calendar` | 1.1.9 | ALLOW-WITH-NOTE | secret at webui/calendar.html:1339; net at webui/calendar.html:8; hosts fonts.googleapis.com |
| `memex` | 0.1.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `memory_hardening` | 0.7.0 | ALLOW-WITH-NOTE | net at helpers/coroutine_guard.py:20; files at helpers/faiss_health.py:18 |
| `misformat_guard` | 0.7.0 | ALLOW-WITH-NOTE | secret at tests/test_cascade_utility_repair.py:34 |
| `mixroute_gateway` | 0.2.0 | ALLOW-WITH-NOTE | secret at api/credits.py:137; net at helpers/console_client.py:29; hosts api.mixroute.ai |
| `mobile_apps` | 1.1.2 | ALLOW-WITH-NOTE | secret at tests/connection.test.mjs:14; net at tests/connection.test.mjs:6; hosts testflight.apple.com, terminallylazy.github.io, github.com |
| `multi_preset_manager` | 0.1.0 | ALLOW-WITH-NOTE | secret at helpers/presets.py:62; net at tests/mpr_samples.py:33; files at helpers/backups.py:119 |
| `multi_project_manager` | 0.1.0 | ALLOW-WITH-NOTE | secret at tests/test_api.py:84; net at tests/test_duplicate.py:21; files at helpers/backups.py:117 |
| `music_generation` | 1.0.0 | ALLOW-WITH-NOTE | secret at skills/music-generation/scripts/lyria-gen.py:213; net at skills/music-generation/scripts/lyria-gen.py:110; hosts openrouter.ai |
| `neuralmind` | — | BLOCK | 1473 files. Too large to pin as line-reviewed. |
| `neuro_core` | 1.1.0 | BLOCK | hooks.py runs pip install networkx. |
| `notebooklm` | 0.1.0 | ALLOW-WITH-NOTE | dl at webui/notebooklm-modal.html:38; shell at execute.py:14; secret at helpers/cli.py:195; net at execute.py:249; files at helpers/cli.py:140; hosts github.com, notebooklm.google.com, www.w3.org |
| `notification_logs` | 1.0.1 | ALLOW-WITH-NOTE | secret at tests/test_logs.py:12; net at tests/test_logs.py:71; hosts logs.test, unexpected.test |
| `obsidian` | 1.4.0 | ALLOW-WITH-NOTE | eval at tests/test_setup_security.py:66; shell at helpers/screencast.py:25; secret at helpers/setup.py:59; net at helpers/screencast.py:27; hosts api.github.com, github.com |
| `okf_manager` | 0.4.0 | BLOCK | scripts/okf_bootstrap_env.py can run pip install. |
| `omaseal` | 0.2.0 | ALLOW-WITH-NOTE | dl at tests/test_review_fixes.py:158; shell at hooks.py:5; secret at helpers/resolve.py:176 |
| `omniroute` | 2.6.9 | ALLOW-WITH-NOTE | dl at hooks.py:98; shell at tests/smoke.py:42; secret at api/combos.py:79; net at execute.py:90; files at tests/smoke.py:336; hosts raw.githubusercontent.com, 192.168.1.7, localtest.me, www.docker.com |
| `open_brain` | 1.0.0 | ALLOW-WITH-NOTE | dl at tests/regression_test.sh:51; shell at hooks.py:8; secret at tests/regression_test.sh:47; net at hooks.py:68; hosts github.com, openrouter.ai, supabase.com, yourproject.supabase.co |
| `open_notebook` | 0.5.2 | ALLOW-WITH-NOTE | dl at hooks.py:69; shell at hooks.py:10; secret at config.py:27; net at client.py:4; Unpinned dependency `httpx>=0.24.0` in requirements.txt. |
| `openrouter_credit_monitor` | 1.1.0 | ALLOW-WITH-NOTE | secret at helpers/state.py:95; net at hooks.py:98; hosts openrouter.ai |
| `openrouter_usage` | 1.3.0 | ALLOW-WITH-NOTE | net at engine/api.py:19; hosts openrouter.ai |
| `openui` | 0.2.3 | BLOCK | webui/renderer/assets/frame.js has a line over 2000 characters (minified or packed), so the tree cannot be line-reviewed. |
| `oscar_aim` | 0.1.0 | ALLOW-WITH-NOTE | eval at tests/test_webui_contract.py:344; shell at tests/test_capture_redaction.py:6; secret at api/accounts.py:138; net at helpers/storage.py:266 |
| `paperclip_zero` | 1.0.1 | ALLOW-WITH-NOTE | secret at helpers/runtime.py:386; net at webui/dashboard.html:11; hosts cdn.jsdelivr.net |
| `parallel_swarm` | 1.0.0 | ALLOW-WITH-NOTE | Unpinned dependency `pytest>=8.0` in requirements-dev.txt. |
| `parley` | 1.0.0 | ALLOW-WITH-NOTE | shell at execute.py:6; secret at api/status.py:30; net at execute.py:21; hosts slack.com, stoat.lan, discord.com, www.w3.org |
| `pascal_editor` | 1.2.1 | BLOCK | 1740 files. Too large to pin as line-reviewed. |
| `phantom_bridge` | 1.4.3.1 | ALLOW-WITH-NOTE | dl at execute.py:100; shell at bridge.py:19; secret at bridge.py:170; net at bridge.py:22; hosts raw.githubusercontent.com, github.com, docs.docker.com, x.com; Unpinned dependency `websockets>=13.1,<17.0` in requirements.txt. |
| `plugin_nester` | 1.0.2 | ALLOW-WITH-NOTE | shell at helpers/nesting.py:26; secret at helpers/nesting.py:921; net at helpers/nesting.py:32; files at helpers/nesting.py:1108; hosts github.com |
| `project_chat_view` | 1.1.1 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `project_manager` | 0.2.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `pwa_fullscreen` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `qmd_memory` | 2.0.0 | ALLOW-WITH-NOTE | shell at execute.py:20; secret at execute.py:89; files at execute.py:70 |
| `qmd_search` | 1.0.0 | ALLOW-WITH-NOTE | shell at initialize.py:9; secret at helpers/qmd_client.py:46; net at initialize.py:29; hosts nodejs.org |
| `readytrader_forex` | 2.0.0 | ALLOW-WITH-NOTE | eval at tests/fake_server.py:52; shell at hooks.py:37; secret at hooks.py:178; net at hooks.py:59; hosts github.com, 169.254.169.254, metadata.google.internal, metadata.azure.com; Unpinned dependency `pytest>=8.0` in requirements-dev.txt. |
| `readytrader_stocks` | 2.0.0 | ALLOW-WITH-NOTE | eval at tests/fake_server.py:52; shell at hooks.py:37; secret at hooks.py:176; net at hooks.py:59; hosts github.com, 169.254.169.254, metadata.google.internal, metadata.azure.com; Unpinned dependency `pytest>=8.0` in requirements-dev.txt. |
| `realtime_voice` | 0.1.3 | ALLOW-WITH-NOTE | shell at dev/prepare_live.py:5; secret at api/session.py:39; net at api/session.py:1; hosts api.openai.com |
| `requests_per_day` | 1.0.0 | ALLOW-WITH-NOTE | net at extensions/python/banners/requests_banner.py:8 |
| `requesty` | 0.9.3 | ALLOW-WITH-NOTE | secret at helpers/preset_status.py:11; net at helpers/catalog.py:18; hosts router.requesty.ai, router.eu.requesty.ai, router.us.requesty.ai, router.ap.requesty.ai |
| `requesty_privacy_agent` | 0.9.3 | ALLOW-WITH-NOTE | eval at tests/test_activation_recovery.py:77; secret at helpers/exception_lifecycle.py:54; net at helpers/dependencies.py:6; hosts github.com, router.eu.requesty.ai, other.test, docs.requesty.ai |
| `resizable_sidebar` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `reviewme` | 0.1.1 | ALLOW-WITH-NOTE | secret at checker.py:136; net at checker.py:50 |
| `rg` | 1.0.0 | ALLOW-WITH-NOTE | shell at tools/rg.py:4; net at webui/config.html:102 |
| `rlm` | 2.0.1 | ALLOW-WITH-NOTE | shell at helpers/bootstrap.py:8; secret at helpers/bootstrap.py:82; net at helpers/bootstrap.py:16; hosts github.com |
| `rrsi` | 0.1.4 | ALLOW-WITH-NOTE | shell at api/images.py:7; secret at helpers/broker.py:213; net at helpers/broker.py:321 |
| `rtk_compression` | 1.1.0 | BLOCK | scripts/setup.sh downloads with curl. |
| `rule_enforcer` | 1.2.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `runtime_cache` | 1.0.1 | ALLOW-WITH-NOTE | secret at helpers/files_memo.py:99; files at helpers/store.py:55 |
| `sam_mesh` | 1.0.1 | ALLOW-WITH-NOTE | shell at helpers/managed_node.py:14; secret at helpers/config.py:305; net at helpers/config.py:691; files at helpers/sovereign.py:223; hosts mesh.sam.alt, embassy.invalid, github.com, caller.invalid; Unpinned dependency `httpx>=0.28.1,<0.29` in requirements.txt. |
| `selectable_theme` | 2.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `sem_review_loop` | 1.2.1 | BLOCK | helpers/installer.py downloads a GitHub release binary and runs it. |
| `sentrysearch` | 0.1.0 | ALLOW-WITH-NOTE | shell at hooks.py:7; secret at sentrysearch/cli.py:327; net at sentrysearch/cli.py:333; files at sentrysearch/chunker.py:272; hosts aistudio.google.com, github.com, help.aliyun.com |
| `seq_logs` | 1.0.0 | ALLOW-WITH-NOTE | secret at tools/fetch_seq_logs.py:61; net at helpers/seq_client.py:27; hosts seq.local |
| `share_chat` | 0.1.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `signal` | 1.1.0 | ALLOW-WITH-NOTE | dl at tests/regression_test.sh:53; shell at hooks.py:7; secret at run_signal_bridge.py:49; net at initialize.py:41; hosts github.com |
| `skill_slash_commands` | 1.5.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `skill_synthesizer` | 1.0.1 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `skillopt_native` | 0.1.0 | ALLOW-WITH-NOTE | dl at helpers/core/utils/json_utils.py:234; shell at helpers/sleep/backend.py:28; secret at helpers/runs.py:52; net at tests/test_parameter_repairs.py:23; files at tests/upstream/test_sleep_adopt_skill_subset.py:390; hosts acct.blob.core.windows.net |
| `skills_finder` | 1.0.0 | ALLOW-WITH-NOTE | secret at api/skills_api.py:73; net at api/skills_api.py:71; hosts skills.sh, raw.githubusercontent.com, api.github.com, github.com |
| `slack` | 1.1.0 | ALLOW-WITH-NOTE | dl at tests/regression_test.sh:53; shell at hooks.py:7; secret at api/slack_bridge_api.py:48; net at initialize.py:37; files at tests/regression_test.sh:537; hosts github.com |
| `slash_shortcuts` | 2.4.8 | ALLOW-WITH-NOTE | shell at hooks.py:5; secret at webui/slash-shortcuts-store.js:576; net at webui/slash-shortcuts-store.js:34 |
| `social_manager` | 1.0.0 | ALLOW-WITH-NOTE | dl at tests/automated_hv.sh:59; shell at hooks.py:8; secret at tests/automated_hv.sh:55; net at tests/automated_hv.sh:12; hosts github.com |
| `stop_process` | 1.0.0 | ALLOW-WITH-NOTE | net at extensions/webui/chat-input-bottom-actions-end/stop-button.html:54; files at api/stop_process.py:93; hosts www.w3.org |
| `superpowers` | 2.0.0 | ALLOW-WITH-NOTE | shell at hooks.py:4; secret at skills/brainstorming/scripts/server.cjs:149; net at runtime/provenance.py:13; hosts github.com, primeradiant.com |
| `surplus_intelligence` | 0.1.0 | ALLOW-WITH-NOTE | secret at tests/test_framework.py:79; net at helpers/routing.py:7; hosts api.surplusintelligence.ai, api.anthropic.com, api.openai.com, api.surplusintelligence.ai.evil.test |
| `tailscale_manager` | 1.0.1 | BLOCK | helpers/tailscale.py:39 runs curl https://tailscale.com/install.sh piped into sh. |
| `technocore_signed` | 0.2.0 | ALLOW-WITH-NOTE | net at helpers/runtime.py:14; hosts technocore.chat |
| `telegram` | 1.1.0 | ALLOW-WITH-NOTE | dl at tests/regression_test.sh:53; shell at hooks.py:8; secret at api/telegram_bridge_api.py:53; net at initialize.py:37; hosts api.telegram.org |
| `theme_plugin` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `thread_plus` | 0.1.8 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `tika_parser` | 1.1.0 | ALLOW-WITH-NOTE | shell at hooks.py:7; secret at helpers/tika_client.py:63; net at hooks.py:11; hosts ..., 192.168.0.167 |
| `tiny_router` | — | BLOCK | The catalog entry has no commit, so it cannot be pinned. |
| `todo_list` | 1.0.1 | ALLOW-WITH-NOTE | net at webui/todo-modal.html:413; hosts www.w3.org |
| `total_commander_plugin` | 1.1.0 | ALLOW-WITH-NOTE | files at helpers/fs_ops.py:82 |
| `tree_ring_memory` | 3.4.2 | ALLOW-WITH-NOTE | shell at helpers/cli.py:8; secret at helpers/cli.py:912; net at scripts/stage-v01512-bundled-binaries.sh:22; hosts github.com |
| `tree_sitter` | 1.1.1 | ALLOW-WITH-NOTE | shell at hooks.py:10; secret at tests/test_real_runtime_parsers.py:20; files at helpers/plugin_service.py:358 |
| `trustedrouter_provider` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `twitterapiio` | 0.1.0 | ALLOW-WITH-NOTE | secret at extensions/python/message_loop_start/_10_twitterapiio_config.py:17 |
| `typesafe_ai` | 1.1.0 | ALLOW-WITH-NOTE | shell at hooks.py:6; secret at tests/check_jev.py:81; net at tests/check_jev.py:16; hosts api.typesafe.ai, console.typesafe.ai; Unpinned dependency `pydantic>=2.12.0,<2.14` in requirements.txt. |
| `vision_sidecar` | 0.7.9 | ALLOW-WITH-NOTE | secret at scripts/enable_vision_slot.py:20; net at hooks.py:47; hosts github.com |
| `welcome_chats` | 1.0.4 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `welcome_files` | 1.1.0 | ALLOW-WITH-NOTE | net at tests/files.test.mjs:12 |
| `welcome_notes` | 1.0.3 | ALLOW-WITH-NOTE | secret at webui/notes-store.js:9; net at tests/ui.test.mjs:36 |
| `whatsapp_automation` | 1.0.0 | ALLOW-WITH-NOTE | plugin.yaml tells the agent to start Chrome with --no-sandbox against https://web.whatsapp.com. |
| `x` | 1.1.0 | ALLOW-WITH-NOTE | dl at tests/regression_test.sh:53; shell at hooks.py:7; secret at api/x_config_api.py:207; net at initialize.py:37; hosts twitter.com, api.twitter.com, developer.x.com, upload.twitter.com |
| `xiaomi_mimo_token_plan` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |
| `xiaomi_provider` | — | BLOCK | The catalog entry has no commit, so it cannot be pinned. |
| `yatca` | 2.4.4 | ALLOW-WITH-NOTE | shell at hooks.py:7; secret at api/test_connection.py:17; net at tools/telegram_send.py:24; files at helpers/handler.py:180; hosts t.me, yourdomain.com; Unpinned dependency `aiogram>=3.15.0` in requirements.txt. |
| `youcom_search` | 1.0.1 | ALLOW-WITH-NOTE | secret at tools/youcom_search.py:22; net at helpers/youcom_client.py:3; hosts api.you.com, ydc-index.io; Unpinned dependency `aiohttp` in dev/requirements-dev.txt. |
| `youtube` | 1.0.0 | ALLOW-WITH-NOTE | dl at tests/automated_hv.sh:54; shell at hooks.py:9; secret at api/youtube_config_api.py:63; net at helpers/sanitize.py:198; hosts www.youtube.com, www.googleapis.com, youtu.be, github.com |
| `youtube_transcribe` | 1.0.0 | ALLOW-WITH-NOTE | dl at tests/regression_test.sh:53; shell at hooks.py:7; secret at tests/regression_test.sh:49; net at helpers/youtube_client.py:144; files at tests/regression_test.sh:442; hosts www.youtube.com, youtu.be, youtube.com |
| `zen_mode_plugin` | 1.0.0 | ALLOW | No network call, shell, eval, download, or credential read in the executable code. |

Copyright Nink Inc.
