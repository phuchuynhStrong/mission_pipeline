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
          'stage': 'build',
          'missions': ['m-auth-15469', 'm-ui-polish', 'm-sse-etag'],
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
            'Yes — dual-auth with 30d deprecation',
            'Switch strictly to Bearer now',
            'Revoke legacy tokens on first pair',
          ],
          'recommendation': 'Yes — dual-auth with 30d deprecation',
          'detail_path': '/files/review-418.html',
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

  /// Creates a FleetStore wired to an in-memory mock HubClient for instant interactive demo.
  static void activateDemoOn(FleetStore store) {
    final stateJson = buildInitialStateJson();
    const jsonHeaders = {'content-type': 'application/json; charset=utf-8'};
    final mock = MockClient((req) async {
      final path = req.url.path;
      if (path == '/api/state') {
        return http.Response(jsonEncode(stateJson), 200, headers: jsonHeaders);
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
      if (path.startsWith('/api/missions/') && !path.endsWith('/transfer') && !path.endsWith('/retry')) {
        final parts = path.split('/');
        final slug = parts.length > 3 ? parts[3] : 'mission_pipeline';
        final id = parts.length > 4 ? parts[4] : 'm-auth-15469';
        return http.Response(
          jsonEncode(buildMissionDetailJson(slug, id)),
          200,
          headers: jsonHeaders,
        );
      }
      if (path.endsWith('/detail')) {
        return http.Response(
          '# Review Context\n\nDual-auth preserves backward compatibility for existing bridges while rolling out revocable per-device tokens.',
          200,
          headers: {'content-type': 'text/plain; charset=utf-8'},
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
