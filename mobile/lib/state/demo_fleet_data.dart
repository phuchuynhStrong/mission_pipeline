import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import '../api/hub_client.dart';
import '../models/fleet_models.dart';
import '../state/fleet_store.dart';

/// Realistic in-memory demo Hub backend so users (and live visual QA) can
/// explore every screen, timeline, artifact, and action without a live VPS.
class DemoFleetHub {
  static Map<String, dynamic> buildInitialStateJson() {
    final now = DateTime.now().toUtc();
    String minAgo(int m) =>
        now.subtract(Duration(minutes: m)).toIso8601String();
    return {
      'mode': 'hub',
      'generated': now.toIso8601String(),
      'machines': [
        {
          'id': 'mac-studio-01',
          'name': 'Mac Studio M3 Ultra',
          'hostname': 'studio-01.local',
          'platform': 'darwin',
          'status': 'online',
          'status_hint': 'online',
          'last_seen': minAgo(0),
          'last_seen_age_sec': 3,
          'max_missions': 4,
          'active_missions': 3,
          'open_escalations': 2,
          'repos': [
            {'name': 'mission_pipeline', 'path': '/Users/phuc/repos/mission_pipeline'},
            {'name': 'fleet-mobile', 'path': '/Users/phuc/repos/fleet-mobile'},
          ],
        },
        {
          'id': 'mbp-16-02',
          'name': 'MacBook Pro 16"',
          'hostname': 'mbp-16.local',
          'platform': 'darwin',
          'status': 'online',
          'status_hint': 'online',
          'last_seen': minAgo(0),
          'last_seen_age_sec': 12,
          'max_missions': 3,
          'active_missions': 1,
          'open_escalations': 0,
          'repos': [
            {'name': 'fleet-mobile', 'path': '/Users/phuc/repos/fleet-mobile'},
          ],
        },
        {
          'id': 'mac-mini-ci',
          'name': 'Mac Mini Lab',
          'hostname': 'mini-lab.local',
          'platform': 'darwin',
          'status': 'draining',
          'status_hint': 'draining',
          'last_seen': minAgo(1),
          'last_seen_age_sec': 38,
          'max_missions': 2,
          'active_missions': 1,
          'open_escalations': 0,
          'repos': [
            {'name': 'mission_pipeline', 'path': '/Users/phuc/repos/mission_pipeline'},
          ],
        },
      ],
      'missions': [
        {
          'repo_slug': 'mission_pipeline',
          'id': 'm-auth-15469',
          'ticket': 'WBS-15469',
          'title': 'Per-device OAuth token rotation & revocation middleware',
          'stage': 'review',
          'status': 'waiting_user',
          'waiting': true,
          'attention': 'Approve token hash migration strategy before merge',
          'updated': minAgo(4),
          'created': minAgo(52),
          'pr': {'number': 418, 'url': 'https://github.com/org/mission_pipeline/pull/418'},
          'stages_order': ['read', 'plan', 'build', 'review', 'verify', 'pr'],
          'stages_summary': {
            'read': {'status': 'done'},
            'plan': {'status': 'done'},
            'build': {'status': 'done'},
            'review': {'status': 'waiting_user', 'rounds': 2},
            'verify': {'status': 'pending'},
            'pr': {'status': 'pending'},
          },
          'terminal': false,
          'autopilot': true,
          'machine_id': 'mac-studio-01',
          'machine_name': 'Mac Studio M3 Ultra',
          'machine_status': 'online',
        },
        {
          'repo_slug': 'fleet-mobile',
          'id': 'm-ui-polish',
          'ticket': 'FLT-204',
          'title': 'Adaptive NavigationRail & lane timeline custom painter',
          'stage': 'build',
          'status': 'running',
          'waiting': false,
          'updated': minAgo(1),
          'created': minAgo(18),
          'stages_order': ['read', 'plan', 'build', 'review', 'verify'],
          'stages_summary': {
            'read': {'status': 'done'},
            'plan': {'status': 'done'},
            'build': {'status': 'running'},
            'review': {'status': 'pending'},
            'verify': {'status': 'pending'},
          },
          'terminal': false,
          'autopilot': false,
          'machine_id': 'mbp-16-02',
          'machine_name': 'MacBook Pro 16"',
          'machine_status': 'online',
        },
        {
          'repo_slug': 'mission_pipeline',
          'id': 'm-sse-etag',
          'ticket': 'WBS-15402',
          'title': 'Weak ETag caching for /api/state mobile polling',
          'stage': 'done',
          'status': 'done',
          'waiting': false,
          'updated': minAgo(95),
          'created': minAgo(160),
          'pr': {'number': 415, 'url': 'https://github.com/org/mission_pipeline/pull/415'},
          'stages_order': ['read', 'plan', 'build', 'review', 'verify', 'pr'],
          'stages_summary': {
            'read': {'status': 'done'},
            'plan': {'status': 'done'},
            'build': {'status': 'done'},
            'review': {'status': 'done'},
            'verify': {'status': 'done'},
            'pr': {'status': 'done'},
          },
          'terminal': true,
          'merged': true,
          'autopilot': true,
          'machine_id': 'mac-studio-01',
          'machine_name': 'Mac Studio M3 Ultra',
          'machine_status': 'online',
        },
      ],
      'epics': [
        {
          'repo_slug': 'mission_pipeline',
          'id': 'e-cloud-hub',
          'ticket': 'EPIC-42',
          'title': 'Cloud Fleet Hub & Companion Mobile App',
          'status': 'building',
          'stage': 'build',
          'updated': minAgo(6),
          'terminal': false,
          'autopilot': true,
          'merged': 1,
          'waits': 1,
          'children': [
            {
              'id': 'm-sse-etag',
              'ticket': 'WBS-15442',
              'title': 'SSE state push with ETag 304 caching',
              'stage': 'done',
              'merged': true,
              'waits_for': [],
              'waiting': false,
              'terminal': true,
            },
            {
              'id': 'm-auth-15469',
              'ticket': 'WBS-15469',
              'title': 'Per-device OAuth token rotation & revocation middleware',
              'stage': 'review',
              'merged': false,
              'waits_for': ['m-sse-etag'],
              'waiting': true,
              'terminal': false,
            },
            {
              'id': 'm-ui-polish',
              'ticket': 'FLT-204',
              'title': 'Companion mobile responsive epic viewer',
              'stage': 'queue',
              'merged': false,
              'waits_for': ['m-auth-15469'],
              'waiting': false,
              'terminal': false,
            },
          ],
          'machine_id': 'mac-studio-01',
          'machine_name': 'Mac Studio M3 Ultra',
          'machine_status': 'online',
        },
      ],
      'items': [
        {
          'id': 'esc-review-418',
          'created': minAgo(6),
          'updated': minAgo(6),
          'station': 'review',
          'mission': {
            'repo_slug': 'mission_pipeline',
            'id': 'm-auth-15469',
            'ticket': 'WBS-15469',
            'title': 'Per-device OAuth token rotation & revocation middleware',
          },
          'question': 'Keep legacy X-Inbox-Token active alongside Bearer device tokens during migration?',
          'options': [
            {
              'label': 'Yes — dual-auth with 30d deprecation',
              'caption': 'Zero downtime for existing bridges while rolling out per-device tokens.',
            },
            {
              'label': 'Switch strictly to Bearer now',
              'caption': 'Requires immediate re-pairing of all connected Macs.',
            },
            {
              'label': 'Revoke legacy tokens on first pair',
              'caption': 'Auto-retires static token once a device completes pairing.',
            },
          ],
          'recommendation': 'Yes — dual-auth with 30d deprecation',
          'detail_path': '/files/guided_review.json',
          'detail_snapshot': {
            'sha256': 'a1b2c3d4e5f6',
            'size': 2048,
            'file': 'esc-review-418.snapshot',
            'captured_at': minAgo(8),
          },
          'thread': [
            {
              'id': 'msg-demo-1',
              'role': 'user',
              'text': 'Does dual-auth still enforce constant-time comparison on both headers?',
              'at': minAgo(6),
              'status': 'sent',
            },
            {
              'id': 'msg-demo-2',
              'role': 'agent',
              'text': 'Yes — both X-Inbox-Token and Bearer device hashes go through timingSafeEqual in auth.mjs.',
              'at': minAgo(5),
              'status': 'sent',
            },
          ],
          'status': 'open',
          'machine_id': 'mac-studio-01',
          'machine_name': 'Mac Studio M3 Ultra',
          'machine_status': 'online',
        },
        {
          'id': 'esc-risk-204',
          'created': minAgo(14),
          'updated': minAgo(14),
          'station': 'risk_gate',
          'mission': {
            'repo_slug': 'mission_pipeline',
            'id': 'm-auth-15469',
            'ticket': 'WBS-15469',
            'title': 'Per-device OAuth token rotation & revocation middleware',
          },
          'question': 'Rate limiter defaults to 10 pair attempts / 5 min per IP. Confirm threshold before enabling in prod?',
          'options': ['Confirm 10 / 5m', 'Tighten to 5 / 10m'],
          'recommendation': 'Confirm 10 / 5m',
          'status': 'open',
          'machine_id': 'mac-studio-01',
          'machine_name': 'Mac Studio M3 Ultra',
          'machine_status': 'online',
        },
      ],
      'notices': [
        {
          'id': 'nt_demo_1',
          'kind': 'merged',
          'text': 'WBS-15442 merged to main via PR #415 (0 review fix rounds, Precheck GREEN)',
          'at': minAgo(18),
          'ticket': 'WBS-15442',
          'machine_id': 'mac-studio-01',
          'machine_name': 'Mac Studio M3 Ultra',
        },
        {
          'id': 'nt_demo_2',
          'kind': 'warn',
          'text': 'Mac Mini Lab is draining — 1 active mission checkpointed before maintenance window; no new work will be scheduled until resumed.',
          'at': minAgo(32),
          'machine_id': 'mac-mini-ci',
          'machine_name': 'Mac Mini Lab',
        },
        {
          'id': 'nt_demo_3',
          'kind': 'precheck',
          'text': 'Precheck A/B picked wb-ai-check for FLT-204 (round-robin cursor updated)',
          'at': minAgo(45),
          'ticket': 'FLT-204',
          'machine_id': 'mbp-16-02',
          'machine_name': 'MacBook Pro 16"',
        },
      ],
      'queue': [
        {
          'id': 'q_demo_1',
          'ticket': 'FLT-210',
          'prompt': 'Add FCM HTTP v1 push notification deep-linking to escalations',
          'repo': '/Users/phuc/repos/fleet-mobile',
          'base_branch': 'main',
          'autopilot': true,
          'mode': 'plan',
          'priority': 10,
          'status': 'queued',
          'created_at': minAgo(9),
        },
      ],
      'scheduler': {
        'enabled': true,
        'policy': 'least_loaded',
        'default_max_missions': 3,
      },
      'coordinator': {
        'status': 'live',
        'online_machines': 3,
        'total_machines': 3,
        'active_workers': 5,
      },
    };
  }

  static Map<String, dynamic> buildMissionDetailJson(String slug, String id) {
    final base = buildInitialStateJson();
    final missions = (base['missions'] as List).cast<Map<String, dynamic>>();
    final match = missions.firstWhere(
      (m) => m['id'] == id,
      orElse: () => missions.first,
    );
    return {
      'mission': match,
      'events': [
        {'at': '00:12', 'text': 'Dispatched reader & validator lanes'},
        {'at': '00:19', 'text': 'Planner produced implementation spec (4 ACs)'},
        {'at': '00:34', 'text': 'Build lane completed — 18 tests passing'},
        {'at': '00:41', 'text': 'Review gate paused — awaiting user approval'},
      ],
      'artifacts': [
        {
          'label': 'QA Handoff Report',
          'kind': 'path',
          'value': '/files/qa-handoff.html',
          'previewable': true,
          'format': 'html',
        },
        {
          'label': 'Implementation Plan',
          'kind': 'path',
          'value': '/files/plan.md',
          'previewable': true,
          'format': 'text',
        },
      ],
      'timeline': {
        'height': 230,
        'columns': [
          {'role': 'reader', 'slots': 1},
          {'role': 'planner', 'slots': 1},
          {'role': 'build', 'slots': 2},
          {'role': 'review', 'slots': 1},
        ],
        'bars': [
          {
            'role': 'reader',
            'slot': 0,
            'name': 'ctx-reader',
            'y1': 8,
            'y2': 44,
            'open': false,
            'outcome': 'succeeded',
            'duration': '4 m',
          },
          {
            'role': 'planner',
            'slot': 0,
            'name': 'architect',
            'y1': 44,
            'y2': 92,
            'open': false,
            'outcome': 'succeeded',
            'duration': '7 m',
          },
          {
            'role': 'build',
            'slot': 0,
            'name': 'impl-core',
            'y1': 92,
            'y2': 168,
            'open': false,
            'outcome': 'succeeded',
            'duration': '15 m',
          },
          {
            'role': 'build',
            'slot': 1,
            'name': 'impl-tests',
            'y1': 112,
            'y2': 164,
            'open': false,
            'outcome': 'succeeded',
            'duration': '9 m',
          },
          {
            'role': 'review',
            'slot': 0,
            'name': 'code-review',
            'y1': 168,
            'y2': 218,
            'open': true,
            'duration': '6 m',
          },
        ],
        'bands': [
          {
            'kind': 'wait',
            'y1': 168,
            'y2': 202,
            'label': 'waiting for you · 6 m',
          },
        ],
        'ticks': [
          {'y': 8, 'label': '00:12'},
          {'y': 92, 'label': '00:23'},
          {'y': 168, 'label': '00:38'},
          {'y': 218, 'label': '00:44'},
        ],
      },
      'git': {
        'branch': 'feat/oauth-device-tokens',
        'base_branch': 'main',
        'repo': '/Users/phuc/repos/$slug',
      },
    };
  }

  static Map<String, dynamic> buildLinearListJson() {
    final now = DateTime.now().toUtc();
    String hrsAgo(int h) => now.subtract(Duration(hours: h)).toIso8601String();
    return {
      'issues': [
        {
          'id': 'lin-15469',
          'identifier': 'WBS-15469',
          'title': 'Per-device OAuth token rotation & revocation middleware',
          'description': '## Goal\nSupport per-device revocable tokens with SHA-256 hashing at rest and dual-auth backward compatibility.\n\n## Acceptance Criteria\n- Exchange short-lived 8-char code for Bearer token\n- Revoke individual devices from Fleet Hub',
          'state': {'name': 'In Progress', 'type': 'started', 'color': '#F59E0B'},
          'priority': 2,
          'priorityLabel': 'High',
          'assignee': {'name': 'Phuc Huynh'},
          'team': {'key': 'WBS', 'name': 'Core Platform'},
          'labels': [
            {'name': 'security'},
            {'name': 'hub'},
          ],
          'url': 'https://linear.app/example/issue/WBS-15469',
          'updatedAt': hrsAgo(1),
          'createdAt': hrsAgo(18),
        },
        {
          'id': 'lin-210',
          'identifier': 'FLT-210',
          'title': 'Add Linear ticket browser & Factory Health to Pactory mobile',
          'description': 'Relay /api/linear/* through online Mac Bridges and render Precheck A/B metrics in the mobile app.',
          'state': {'name': 'Todo', 'type': 'unstarted', 'color': '#6366F1'},
          'priority': 1,
          'priorityLabel': 'Urgent',
          'assignee': {'name': 'Phuc Huynh'},
          'team': {'key': 'FLT', 'name': 'Fleet'},
          'labels': [
            {'name': 'mobile'},
            {'name': 'linear'},
          ],
          'url': 'https://linear.app/example/issue/FLT-210',
          'updatedAt': hrsAgo(2),
          'createdAt': hrsAgo(24),
        },
        {
          'id': 'lin-15442',
          'identifier': 'WBS-15442',
          'title': 'Fix worktree cleanup when branch already deleted on remote',
          'description': 'Prune stale git worktrees safely even if upstream tracking branch is gone.',
          'state': {'name': 'Done', 'type': 'completed', 'color': '#22C55E'},
          'priority': 3,
          'priorityLabel': 'Medium',
          'assignee': {'name': 'Phuc Huynh'},
          'team': {'key': 'WBS', 'name': 'Core Platform'},
          'labels': [
            {'name': 'bug'},
          ],
          'url': 'https://linear.app/example/issue/WBS-15442',
          'updatedAt': hrsAgo(6),
          'createdAt': hrsAgo(48),
        },
      ],
      'truncated': false,
      'fetched_at': now.toIso8601String(),
    };
  }

  static Map<String, dynamic> buildHealthJson() {
    final now = DateTime.now().toUtc();
    String daysAgo(int d) => now.subtract(Duration(days: d)).toIso8601String();
    return {
      'lines': [
        {
          'id': '20261214T100000-m-15442',
          'at': daysAgo(0),
          'merged_at': daysAgo(0),
          'mission': {
            'repo_slug': 'mission_pipeline',
            'id': 'm-15442',
            'ticket': 'WBS-15442',
            'title': 'Fix worktree cleanup when branch already deleted',
          },
          'pr': {'number': 415, 'url': 'https://github.com/org/mission_pipeline/pull/415'},
          'pr_open_to_merge_min': 48,
          'wall_minutes': 34,
          'agent_minutes': 22,
          'review_fix_rounds': 0,
          'greptile': '5/5',
          'risk': {'agent': 'Low', 'phuc': 'Low'},
          'precheck_gate': 'GREEN',
          'precheck_method': 'autogate',
          'precheck': {
            'method': 'autogate',
            'surface': 'field',
            'kind': 'bug',
            'duration_sec': 420,
            'bugs_found': 1,
            'ui_defects_found': 0,
            'false_positives': 0,
            'qa_escapes': 0,
            'expecteds_covered_pct': 92,
          },
          'machine_id': 'mac-studio-01',
          'machine_name': 'Mac Studio M3 Ultra',
        },
        {
          'id': '20261213T160000-m-201',
          'at': daysAgo(1),
          'merged_at': daysAgo(1),
          'mission': {
            'repo_slug': 'fleet-mobile',
            'id': 'm-201',
            'ticket': 'FLT-201',
            'title': 'Monochrome Linear theme & adaptive rail',
          },
          'pr': {'number': 412, 'url': 'https://github.com/org/fleet-mobile/pull/412'},
          'pr_open_to_merge_min': 72,
          'wall_minutes': 51,
          'agent_minutes': 39,
          'review_fix_rounds': 1,
          'greptile': '4/5',
          'risk': {'agent': 'Medium', 'phuc': 'Medium'},
          'precheck_gate': 'GREEN',
          'precheck_method': 'wb-ai-check',
          'precheck': {
            'method': 'wb-ai-check',
            'surface': 'field',
            'kind': 'feature',
            'duration_sec': 540,
            'bugs_found': 2,
            'ui_defects_found': 1,
            'false_positives': 0,
            'qa_escapes': 0,
            'expecteds_covered_pct': 96,
          },
          'machine_id': 'mbp-16-02',
          'machine_name': 'MacBook Pro 16"',
        },
      ],
      'summary': {
        'n': 14,
        'total': 18,
        'enough': false,
        'window_days': 30,
        'strip': [
          {
            'key': 'open_to_merge',
            'label': 'PR open → merge',
            'value': 1.1,
            'unit': 'h',
            'detail': 'median of 14',
            'series': [1.8, 1.4, 1.2, 0.9, 1.1, 0.8],
          },
          {
            'key': 'first_pass',
            'label': 'First-pass yield',
            'value': 79,
            'unit': '%',
            'detail': '11 of 14 clean merges',
            'series': [1, 1, 0, 1, 1, 1],
          },
          {
            'key': 'risk_agreement',
            'label': 'Risk agreement',
            'value': 92,
            'unit': '%',
            'detail': 'agent vs Phuc, 12/13',
            'series': [1, 1, 1, 0, 1, 1],
          },
          {
            'key': 'revert_rate',
            'label': 'Revert rate',
            'value': 0,
            'unit': '%',
            'detail': '0 of 14 merges',
            'series': [0, 0, 0, 0, 0, 0],
          },
        ],
        'failures': [
          {
            'station': 'review',
            'cause': '2 or more fix rounds',
            'count': 2,
            'line_ids': ['20261211T100000-m-190'],
            'last': {'ticket': 'WBS-15410', 'at': daysAgo(3)},
          },
        ],
      },
      'evals': [
        {
          'name': 'review-gate-eval',
          'runs': [
            {'run': '2026-12-14', 'passed': 19, 'total': 20, 'pct': 95},
            {'run': '2026-12-10', 'passed': 17, 'total': 20, 'pct': 85},
          ],
        },
      ],
    };
  }

  static List<Map<String, dynamic>> buildProposalsJson() {
    final now = DateTime.now().toUtc();
    return [
      {
        'id': 'prop-20261214-01',
        'created': now.subtract(const Duration(hours: 5)).toIso8601String(),
        'title': 'Auto-skip redundant build step when only docs changed',
        'why': '3 recent docs-only missions spent 4m each running full test suites.',
        'target': 'skills/mission-pipeline/SKILL.md',
        'status': 'needs_review',
        'evidence': ['20261214T100000-m-15442'],
      },
    ];
  }

  /// Creates a FleetStore wired to an in-memory mock HubClient for instant interactive demo.
  static void activateDemoOn(FleetStore store) {
    final stateJson = buildInitialStateJson();
    final linearJson = buildLinearListJson();
    final healthJson = buildHealthJson();
    final proposals = buildProposalsJson();
    const jsonHeaders = {'content-type': 'application/json; charset=utf-8'};
    final mock = MockClient((req) async {
      final path = req.url.path;
      if (path == '/api/state') {
        return http.Response(jsonEncode(stateJson), 200, headers: jsonHeaders);
      }
      if (path == '/api/health') {
        return http.Response(jsonEncode(healthJson), 200, headers: jsonHeaders);
      }
      if (path == '/api/proposals') {
        return http.Response(
          jsonEncode({'proposals': proposals}),
          200,
          headers: jsonHeaders,
        );
      }
      if (path.startsWith('/api/proposals/') && path.endsWith('/decide')) {
        final parts = path.split('/');
        final pid = parts.length > 3 ? Uri.decodeComponent(parts[3]) : '';
        final body = jsonDecode(req.body) as Map<String, dynamic>;
        for (final p in proposals) {
          if (p['id'] == pid) {
            p['status'] = body['decision'];
            p['decision'] = {
              'at': DateTime.now().toUtc().toIso8601String(),
              'note': body['note'],
            };
          }
        }
        return http.Response(jsonEncode({'ok': true}), 200, headers: jsonHeaders);
      }
      if (path == '/api/coordinator/chat' && req.method == 'POST') {
        final body = jsonDecode(req.body) as Map<String, dynamic>;
        final text = (body['text'] ?? '').toString().trim();
        final cc = (stateJson['coordinator_chat'] as Map<String, dynamic>?) ??
            <String, dynamic>{'updated': null, 'discussing': false, 'thread': <dynamic>[]};
        final thread = (cc['thread'] as List?) ?? <dynamic>[];
        final msg = <String, dynamic>{
          'id': 'cc-demo-${thread.length + 1}',
          'role': 'user',
          'text': text,
          'at': DateTime.now().toUtc().toIso8601String(),
          'status': 'sent',
        };
        thread.add(msg);
        cc['thread'] = thread;
        cc['discussing'] = true;
        cc['updated'] = msg['at'];
        stateJson['coordinator_chat'] = cc;
        return http.Response(
          jsonEncode({'ok': true, 'message': msg, 'chat': cc}),
          200,
          headers: jsonHeaders,
        );
      }
      if (path.startsWith('/api/notices/') && path.endsWith('/clear')) {
        final parts = path.split('/');
        final nid = parts.length > 3 ? Uri.decodeComponent(parts[3]) : '';
        final notices = stateJson['notices'] as List?;
        notices?.removeWhere((n) => (n as Map)['id'] == nid);
        return http.Response(jsonEncode({'ok': true}), 200, headers: jsonHeaders);
      }
      if (path == '/api/linear/list') {
        return http.Response(jsonEncode(linearJson), 200, headers: jsonHeaders);
      }
      if (path == '/api/linear/search') {
        final q = (req.url.queryParameters['q'] ?? '').toLowerCase();
        final issues = (linearJson['issues'] as List)
            .where((raw) {
              final m = raw as Map;
              return m['identifier'].toString().toLowerCase().contains(q) ||
                  m['title'].toString().toLowerCase().contains(q);
            })
            .toList();
        return http.Response(
          jsonEncode({'issues': issues, 'fetched_at': linearJson['fetched_at']}),
          200,
          headers: jsonHeaders,
        );
      }
      if (path.startsWith('/api/linear/issue/')) {
        final lid = Uri.decodeComponent(path.substring('/api/linear/issue/'.length));
        final issues = (linearJson['issues'] as List).cast<Map<String, dynamic>>();
        final match = issues.firstWhere(
          (i) => i['identifier'] == lid || i['id'] == lid,
          orElse: () => issues.first,
        );
        return http.Response(
          jsonEncode({
            'issue': match,
            'comments': [
              {
                'id': 'c1',
                'body': 'Bridge relay verified end-to-end with unit tests.',
                'user': {'name': 'Phuc Huynh'},
                'createdAt': DateTime.now().toUtc().subtract(const Duration(minutes: 25)).toIso8601String(),
              },
            ],
            'children': const [],
            'attachments': const [],
            'relations': const [],
            'fetched_at': DateTime.now().toUtc().toIso8601String(),
          }),
          200,
          headers: jsonHeaders,
        );
      }
      if (path == '/api/repos') {
        return http.Response(
          jsonEncode({
            'repos': [
              {'name': 'mission_pipeline', 'path': '/Users/phuc/repos/mission_pipeline'},
              {'name': 'fleet-mobile', 'path': '/Users/phuc/repos/fleet-mobile'},
            ],
          }),
          200,
          headers: jsonHeaders,
        );
      }
      if (path.startsWith('/api/epics/') && path.endsWith('/autopilot')) {
        final body = jsonDecode(req.body) as Map<String, dynamic>;
        final epics = stateJson['epics'] as List?;
        if (epics != null) {
          for (final raw in epics) {
            if (raw is Map) {
              raw['autopilot'] = body['autopilot'] == true;
            }
          }
        }
        return http.Response(
          jsonEncode({'ok': true, 'autopilot': body['autopilot'] == true}),
          200,
          headers: jsonHeaders,
        );
      }
      if (path.startsWith('/api/epics/') && path.endsWith('/artifact')) {
        final idx = req.url.queryParameters['idx'];
        if (idx == '0') {
          return http.Response(
            '<html><body style="font-family:-apple-system,sans-serif;padding:16px"><h2>Epic Build Order</h2><p>Wave 1: WBS-15442 → Wave 2: WBS-15469 → Wave 3: FLT-204</p></body></html>',
            200,
            headers: {'content-type': 'text/html; charset=utf-8'},
          );
        }
        return http.Response(
          '{"m-auth-15469":{"waits_for":["m-sse-etag"],"why":"Needs ETag state sync"},"m-ui-polish":{"waits_for":["m-auth-15469"],"why":"Uses device auth token"}}',
          200,
          headers: {'content-type': 'application/json; charset=utf-8'},
        );
      }
      if (path.startsWith('/api/epics/')) {
        final epics = (stateJson['epics'] as List?)?.cast<Map<String, dynamic>>() ?? const [];
        final epic = epics.isNotEmpty ? epics.first : <String, dynamic>{};
        return http.Response(
          jsonEncode({
            'epic': epic,
            'events': [
              {'at': '16:10', 'text': 'Epic EPIC-42 created with 3 child missions'},
              {'at': '16:28', 'text': 'Build order resolved into 3 waves'},
              {'at': '16:52', 'text': 'WBS-15442 merged (1/3 merged)'},
            ],
            'order': {
              'ready': true,
              'waits': [
                {'from': 'm-auth-15469', 'to': 'm-sse-etag', 'why': 'Needs ETag state sync'},
                {'from': 'm-ui-polish', 'to': 'm-auth-15469', 'why': 'Uses device auth token'},
              ],
            },
            'waves': {
              'm-sse-etag': 1,
              'm-auth-15469': 2,
              'm-ui-polish': 3,
            },
            'artifacts': [
              {
                'label': 'order page',
                'kind': 'path',
                'value': '/files/mission_pipeline/e-cloud-hub/order.html',
                'previewable': true,
                'format': 'html',
              },
              {
                'label': 'order data',
                'kind': 'path',
                'value': '/files/mission_pipeline/e-cloud-hub/order.json',
                'previewable': true,
                'format': 'text',
              },
            ],
          }),
          200,
          headers: jsonHeaders,
        );
      }
      if (path.startsWith('/api/missions/') && path.endsWith('/artifact')) {
        final idx = req.url.queryParameters['idx'];
        if (idx == '0') {
          return http.Response(
            '<html><body style="font-family:-apple-system,sans-serif;padding:16px"><h2>QA Handoff</h2><p>All 18 unit & integration tests passed.</p></body></html>',
            200,
            headers: {'content-type': 'text/html; charset=utf-8'},
          );
        }
        return http.Response(
          '# Implementation Plan\n\n1. Add SHA-256 device token store\n2. Support dual-auth middleware\n3. Verify rate limiting (10 req / 5m)',
          200,
          headers: {'content-type': 'text/plain; charset=utf-8'},
        );
      }
      if (path.startsWith('/api/missions/') &&
          !path.endsWith('/transfer') &&
          !path.endsWith('/retry') &&
          !path.endsWith('/fix') &&
          !path.endsWith('/message') &&
          !path.endsWith('/action')) {
        final parts = path.split('/');
        final slug = parts.length > 3 ? parts[3] : 'mission_pipeline';
        final id = parts.length > 4 ? parts[4] : 'm-auth-15469';
        return http.Response(
          jsonEncode(buildMissionDetailJson(slug, id)),
          200,
          headers: jsonHeaders,
        );
      }
      if (path.endsWith('/guided-review')) {
        final ver = req.url.queryParameters['version'] ?? 'current';
        return http.Response(
          jsonEncode({
            'version': ver,
            'diff_found': true,
            'diff_path': '/files/changes.diff',
            'review': {
              'schema': 'guided-review/v1',
              'title': 'OAuth Device Token Rotation & Dual-Auth Middleware',
              'summary': 'Adds revocable SHA-256 device tokens while preserving X-Inbox-Token fallback.',
              'sections': [],
            },
            'coverage': {
              'total_diff_files': 2,
              'covered_files': ['inbox/lib/auth.mjs', 'inbox/server.mjs'],
              'uncovered_files': [],
              'unknown_files': [],
              'verified': true,
              'sections': [
                {
                  'id': 'sec-auth',
                  'title': '1. Dual-auth token verification',
                  'summary': 'Checks Bearer device tokens first, then falls back to legacy X-Inbox-Token.',
                  'files': [
                    {
                      'path': 'inbox/lib/auth.mjs',
                      'status': 'modified',
                      'in_diff': true,
                      'note': 'Uses crypto.timingSafeEqual for both token paths.',
                      'hunks_data': [
                        {
                          'header': '@@ -42,4 +42,8 @@ export function verifyToken(req)',
                          'lines': [
                            ' const bearer = parseBearer(req.headers.authorization);',
                            '+if (bearer && verifyDeviceToken(bearer)) {',
                            '+  return { ok: true, mode: "paired" };',
                            '+}',
                            ' const legacy = req.headers["x-inbox-token"];',
                            ' return verifyLegacyToken(legacy);',
                          ],
                        },
                      ],
                    },
                  ],
                },
                {
                  'id': 'sec-routes',
                  'title': '2. Rate-limited pair exchange',
                  'summary': 'Caps pair code exchanges to 10 attempts per 5 minutes per IP.',
                  'files': [
                    {
                      'path': 'inbox/server.mjs',
                      'status': 'modified',
                      'in_diff': true,
                      'note': 'Logs rejected attempts without leaking pair codes.',
                      'hunks_data': [
                        {
                          'header': '@@ -120,3 +120,6 @@ async function handlePairExchange(req, res)',
                          'lines': [
                            '+if (!pairLimiter.allow(clientIp(req))) {',
                            '+  return sendJson(res, 429, { error: "rate_limited" });',
                            '+}',
                            ' const body = await readJson(req);',
                          ],
                        },
                      ],
                    },
                  ],
                },
              ],
              'uncovered_diffs': [],
            },
          }),
          200,
          headers: jsonHeaders,
        );
      }
      if (path.endsWith('/detail')) {
        final wantMeta = req.url.queryParameters['meta'] == '1';
        final ver = req.url.queryParameters['version'] ?? 'current';
        if (wantMeta) {
          return http.Response(
            jsonEncode({
              'detail_path': '/files/guided_review.json',
              'filename': 'guided_review.json',
              'kind': 'guided_review',
              'content_type': 'application/json; charset=utf-8',
              'stale': true,
              'snapshot_available': true,
              'live_exists': true,
              'sent_sha256': 'a1b2c3d4e5f6',
              'current_sha256': '998877665544',
              'version': ver,
            }),
            200,
            headers: jsonHeaders,
          );
        }
        return http.Response(
          ver == 'sent'
              ? '# Review Context (Sent Snapshot)\n\nOriginal diff before rate-limiter tweak.'
              : '# Review Context (Current)\n\nDual-auth preserves backward compatibility for existing bridges while rolling out revocable per-device tokens.',
          200,
          headers: {
            'content-type': 'text/plain; charset=utf-8',
            'x-detail-version': ver,
            'x-detail-stale': '1',
            'x-detail-snapshot-available': '1',
            'x-detail-filename': 'guided_review.json',
          },
        );
      }
      return http.Response(jsonEncode({'ok': true}), 200, headers: jsonHeaders);
    });

    store.attachDemoClient(
      config: const ConnectionConfig(
        hubUrl: 'https://demo.fleet-hub.local',
        token: 'demo-token',
        deviceName: 'Demo Preview',
        authMode: AuthMode.direct,
      ),
      client: HubClient(
        baseUrl: 'https://demo.fleet-hub.local',
        token: 'demo-token',
        httpClient: mock,
      ),
      initialState: FleetState.fromJson(stateJson),
      initialRepos: const [
        RepoInfo(name: 'mission_pipeline', path: '/Users/phuc/repos/mission_pipeline'),
        RepoInfo(name: 'fleet-mobile', path: '/Users/phuc/repos/fleet-mobile'),
      ],
    );
  }
}
