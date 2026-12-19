import 'dart:convert';

import 'package:fleet_mobile/api/hub_client.dart';
import 'package:fleet_mobile/models/fleet_models.dart';
import 'package:fleet_mobile/screens/coordinator_chat_screen.dart';
import 'package:fleet_mobile/screens/epic_detail_screen.dart';
import 'package:fleet_mobile/screens/fleet_screen.dart';
import 'package:fleet_mobile/screens/health_screen.dart';
import 'package:fleet_mobile/screens/home_shell.dart';
import 'package:fleet_mobile/screens/inbox_screen.dart';
import 'package:fleet_mobile/screens/linear_screen.dart';
import 'package:fleet_mobile/screens/mission_detail_screen.dart';
import 'package:fleet_mobile/screens/missions_screen.dart';
import 'package:fleet_mobile/screens/pair_screen.dart';
import 'package:fleet_mobile/services/ota_updater.dart';
import 'package:fleet_mobile/state/fleet_store.dart';
import 'package:fleet_mobile/theme/fleet_theme.dart';
import 'package:fleet_mobile/widgets/lane_timeline.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

Map<String, dynamic> _sampleStateJson() => {
  'mode': 'hub',
  'machines': [
    {
      'id': 'mac-1',
      'name': 'MacBook Pro',
      'status': 'online',
      'active_missions': 1,
      'max_missions': 3,
      'open_escalations': 1,
      'last_seen_age_sec': 4,
    },
    {
      'id': 'mac-2',
      'name': 'Mac Studio',
      'status': 'online',
      'active_missions': 0,
      'max_missions': 4,
      'open_escalations': 0,
      'last_seen_age_sec': 10,
    },
  ],
  'missions': [
    {
      'repo_slug': 'app',
      'id': 'm1',
      'ticket': 'WBS-15469',
      'title': 'Auth refactor',
      'stage': 'review',
      'status': 'waiting_user',
      'waiting': true,
      'autopilot': true,
      'stages_order': ['plan', 'build', 'review'],
      'stages_summary': {
        'plan': {'status': 'done'},
        'build': {'status': 'done'},
        'review': {'status': 'waiting_user'},
      },
      'machine_id': 'mac-1',
      'machine_name': 'MacBook Pro',
      'machine_status': 'online',
    },
  ],
  'epics': [
    {
      'repo_slug': 'app',
      'id': 'e1',
      'ticket': 'WBS-100',
      'title': 'Auth Epic',
      'stage': 'build',
      'missions': ['m1'],
      'machine_id': 'mac-1',
      'machine_name': 'MacBook Pro',
    },
  ],
  'items': [
    {
      'id': 'esc-1',
      'station': 'review',
      'mission': {
        'repo_slug': 'app',
        'id': 'm1',
        'ticket': 'WBS-15469',
        'title': 'Auth refactor',
      },
      'question': 'Approve approach for auth refactor?',
      'options': ['Approve', 'Revise'],
      'recommendation': 'Approve',
      'detail_path': '/files/detail.html',
      'status': 'open',
      'machine_id': 'mac-1',
      'machine_name': 'MacBook Pro',
      'machine_status': 'online',
    },
  ],
  'queue': [
    {
      'id': 'q_1',
      'ticket': 'WBS-777',
      'repo': '/Users/phuc/app',
      'status': 'queued',
    },
  ],
  'scheduler': {
    'enabled': false,
    'policy': 'least_loaded',
    'default_max_missions': 3,
  },
  'coordinator': {
    'status': 'live',
    'online_machines': 2,
    'total_machines': 2,
  },
};

FleetState _sampleState() => FleetState.fromJson(_sampleStateJson());

FleetStore _makeStore({
  required List<String> recordedRequests,
  MockClientHandler? extraHandler,
  bool seed = true,
}) {
  final mock = MockClient((req) async {
    recordedRequests.add('${req.method} ${req.url.path}');
    if (extraHandler != null) {
      final resp = await extraHandler(req);
      if (resp.statusCode != 404) return resp;
    }
    if (req.url.path == '/api/state') {
      return http.Response(jsonEncode(_sampleStateJson()), 200);
    }
    if (req.url.path == '/api/repos') {
      return http.Response(
        jsonEncode({
          'repos': [
            {'name': 'app', 'path': '/Users/phuc/app'},
          ],
        }),
        200,
      );
    }
    return http.Response(jsonEncode({'ok': true}), 200);
  });

  final store = FleetStore(
    storage: InMemoryConnectionStorage(),
    enableSse: false,
    clientFactory: (url, tok) =>
        HubClient(baseUrl: url, token: tok, httpClient: mock),
    pairExchangeFn: ({
      required hubUrl,
      required code,
      required name,
      required platform,
    }) async {
      recordedRequests.add('PAIR $hubUrl $code');
      return const PairExchangeResult(
        deviceId: 'dev_1',
        deviceToken: 'dev_tok_1',
      );
    },
  );

  if (seed) {
    store.seedForTest(
      config: const ConnectionConfig(
        hubUrl: 'https://hub.example.com',
        token: 'tok',
      ),
      state: _sampleState(),
      repos: const [RepoInfo(name: 'app', path: '/Users/phuc/app')],
    );
  }
  return store;
}

Widget _wrap(Widget child) {
  return MaterialApp(
    theme: FleetTheme.light(),
    home: child,
  );
}

void main() {
  testWidgets('PairScreen pairs via 8-char code and connects via direct token', (tester) async {
    final calls = <String>[];
    final store = _makeStore(recordedRequests: calls, seed: false);

    await tester.pumpWidget(_wrap(PairScreen(store: store)));

    await tester.enterText(
      find.byKey(const Key('pair_hub_url_field')),
      'https://hub.example.com',
    );
    await tester.enterText(
      find.byKey(const Key('pair_code_field')),
      'ABCD1234',
    );
    await tester.tap(find.byKey(const Key('pair_submit_button')));
    await tester.pumpAndSettle();

    expect(calls, contains('PAIR https://hub.example.com ABCD1234'));
    expect(store.isConnected, isTrue);
  });

  testWidgets('InboxScreen renders escalation, live missions, and submits Answer', (tester) async {
    final calls = <String>[];
    final store = _makeStore(recordedRequests: calls);

    await tester.pumpWidget(_wrap(InboxScreen(store: store)));

    expect(find.text('Needs Attention'), findsOneWidget);
    expect(find.text('In Progress'), findsOneWidget);
    expect(find.text('Approve approach for auth refactor?'), findsOneWidget);
    expect(find.text('Recommended'), findsOneWidget);
    expect(find.textContaining('MacBook Pro'), findsWidgets);

    // Expand options to inspect full choice list
    await tester.tap(find.byKey(const Key('inbox_expand_btn_esc-1')));
    await tester.pumpAndSettle();
    expect(find.text('Revise'), findsOneWidget);

    await tester.tap(find.byKey(const Key('inbox_answer_btn_esc-1')));
    await tester.pumpAndSettle();

    expect(calls, contains('POST /api/items/esc-1/answer'));
  });

  testWidgets('InboxScreen adapts cleanly on phone (375px) and wide desktop (1280px)', (tester) async {
    final calls = <String>[];
    final store = _makeStore(recordedRequests: calls);

    // Narrow phone viewport
    tester.view.physicalSize = const Size(375, 812);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);

    await tester.pumpWidget(_wrap(InboxScreen(store: store)));
    await tester.pumpAndSettle();
    expect(find.text('Needs Attention'), findsOneWidget);
    expect(find.text('In Progress'), findsOneWidget);
    expect(tester.takeException(), isNull);

    // Wide desktop two-column viewport
    tester.view.physicalSize = const Size(1280, 800);
    await tester.pumpWidget(_wrap(InboxScreen(store: store)));
    await tester.pumpAndSettle();
    expect(find.text('Needs Attention'), findsOneWidget);
    expect(find.text('In Progress'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('MissionsScreen toggles collapsible search and quick-answers waiting mission', (tester) async {
    final calls = <String>[];
    final store = _makeStore(recordedRequests: calls);

    await tester.pumpWidget(_wrap(MissionsScreen(store: store)));

    // Search field is collapsed by default
    expect(find.byKey(const Key('missions_search_field')), findsNothing);
    await tester.tap(find.byKey(const Key('missions_search_toggle')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('missions_search_field')), findsOneWidget);

    // Quick Answer chip opens escalation sheet and answers inline
    await tester.tap(find.byKey(const Key('mission_quick_answer_m1')));
    await tester.pumpAndSettle();
    expect(find.text('Approve approach for auth refactor?'), findsOneWidget);
    await tester.tap(find.byKey(const Key('inbox_answer_btn_esc-1')));
    await tester.pumpAndSettle();
    expect(calls, contains('POST /api/items/esc-1/answer'));
  });

  testWidgets('MissionDetailScreen renders inline escalation triage and wide 2-column layout', (tester) async {
    final calls = <String>[];
    final store = _makeStore(
      recordedRequests: calls,
      extraHandler: (req) async {
        if (req.url.path == '/api/missions/app/m1') {
          return http.Response(
            jsonEncode({
              'mission': {
                'repo_slug': 'app',
                'id': 'm1',
                'ticket': 'WBS-15469',
                'title': 'Auth refactor',
                'stage': 'review',
                'status': 'waiting_user',
                'waiting': true,
                'stages_order': ['plan', 'build', 'review'],
                'machine_id': 'mac-1',
                'machine_name': 'MacBook Pro',
                'machine_status': 'online',
              },
              'events': [
                {'at': '20:00', 'text': 'Waiting for review approval'},
              ],
              'artifacts': const [],
              'timeline': {
                'height': 100,
                'columns': const [],
                'bars': const [],
                'bands': const [],
                'ticks': const [],
              },
            }),
            200,
          );
        }
        return http.Response('not found', 404);
      },
    );

    tester.view.physicalSize = const Size(1200, 800);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);

    await tester.pumpWidget(
      _wrap(
        MissionDetailScreen(
          store: store,
          summary: store.state.missions.single,
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('detail_inline_escalation')), findsOneWidget);
    await tester.tap(find.byKey(const Key('inbox_answer_btn_esc-1')));
    await tester.pumpAndSettle();
    expect(calls, contains('POST /api/items/esc-1/answer'));
    expect(tester.takeException(), isNull);
  });

  testWidgets('MissionsScreen renders queue banner, missions, and Launch Sheet', (tester) async {
    final calls = <String>[];
    final store = _makeStore(recordedRequests: calls);

    await tester.pumpWidget(_wrap(MissionsScreen(store: store)));

    expect(find.text('Pending Fleet Queue'), findsOneWidget);
    expect(find.text('WBS-777'), findsOneWidget);
    expect(find.text('Auth refactor'), findsOneWidget);
    expect(find.text('Auth Epic'), findsOneWidget);

    // Cancel queued item
    await tester.tap(find.byKey(const Key('queue_cancel_q_1')));
    await tester.pumpAndSettle();
    expect(calls, contains('POST /api/fleet/queue/q_1/cancel'));

    // Open Launch Sheet and submit
    await tester.tap(find.byKey(const Key('missions_launch_fab')));
    await tester.pumpAndSettle();
    expect(find.text('Launch Mission'), findsWidgets);

    await tester.enterText(
      find.byKey(const Key('launch_ticket_field')),
      'WBS-2026',
    );
    await tester.ensureVisible(find.byKey(const Key('launch_submit_btn')));
    await tester.tap(find.byKey(const Key('launch_submit_btn')));
    await tester.pumpAndSettle();

    expect(calls, contains('POST /api/launch'));
  });

  testWidgets('MissionDetailScreen renders timeline painter and triggers transfer/retry', (tester) async {
    final calls = <String>[];
    final store = _makeStore(
      recordedRequests: calls,
      extraHandler: (req) async {
        if (req.url.path == '/api/missions/app/m1') {
          return http.Response(
            jsonEncode({
              'mission': {
                'repo_slug': 'app',
                'id': 'm1',
                'ticket': 'WBS-15469',
                'title': 'Auth refactor',
                'stage': 'review',
                'stages_order': ['plan', 'build', 'review'],
                'machine_id': 'mac-1',
                'machine_name': 'MacBook Pro',
                'machine_status': 'online',
              },
              'events': [
                {'at': '2026-12-10T20:00:00Z', 'text': 'Build complete'},
              ],
              'artifacts': [
                {
                  'label': 'QA handoff',
                  'kind': 'path',
                  'value': '/files/qa-handoff.html',
                  'previewable': true,
                  'format': 'html',
                },
              ],
              'timeline': {
                'height': 140,
                'columns': [
                  {'role': 'build', 'slots': 1},
                ],
                'bars': [
                  {
                    'role': 'build',
                    'slot': 0,
                    'name': 'impl',
                    'y1': 10,
                    'y2': 90,
                    'duration': '8 m',
                  },
                ],
                'bands': [],
                'ticks': [
                  {'y': 10, 'label': '20:00'},
                ],
              },
            }),
            200,
          );
        }
        return http.Response('not found', 404);
      },
    );

    await tester.pumpWidget(
      _wrap(
        MissionDetailScreen(
          store: store,
          summary: store.state.missions.single,
        ),
      ),
    );
    await tester.pumpAndSettle();

    await tester.scrollUntilVisible(
      find.byType(LaneTimelineWidget),
      200,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.byType(LaneTimelineWidget), findsOneWidget);

    await tester.scrollUntilVisible(
      find.text('QA handoff'),
      200,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.text('QA handoff'), findsOneWidget);

    await tester.drag(find.byType(ListView), const Offset(0, -350));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('detail_transfer_btn')));
    await tester.pumpAndSettle();
    expect(calls, contains('POST /api/missions/app/m1/transfer'));

    await tester.tap(find.byKey(const Key('detail_retry_btn')));
    await tester.pumpAndSettle();
    expect(calls, contains('POST /api/missions/app/m1/retry'));
  });

  testWidgets('FleetScreen renders Macs and triggers Drain and Auto-dispatch', (tester) async {
    final calls = <String>[];
    final store = _makeStore(recordedRequests: calls);

    await tester.pumpWidget(_wrap(FleetScreen(store: store)));

    expect(find.text('MacBook Pro'), findsOneWidget);
    expect(find.text('Mac Studio'), findsOneWidget);

    // Toggle Auto-dispatch switch
    await tester.tap(find.byKey(const Key('fleet_autodispatch_switch')));
    await tester.pumpAndSettle();
    expect(calls, contains('POST /api/fleet/scheduler'));

    // Drain MacBook Pro (confirms drain dialog when activeMissions > 0)
    await tester.ensureVisible(find.byKey(const Key('fleet_drain_btn_mac-1')));
    await tester.tap(find.byKey(const Key('fleet_drain_btn_mac-1')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('fleet_drain_confirm_btn')));
    await tester.pumpAndSettle();
    expect(calls, contains('POST /api/fleet/machines/mac-1/drain'));
  });

  testWidgets('InboxScreen renders Inbox Zero actions and bulk-clears notices', (tester) async {
    final calls = <String>[];
    final mock = MockClient((req) async {
      calls.add('${req.method} ${req.url.path}');
      return http.Response(jsonEncode({'ok': true}), 200);
    });
    final store = FleetStore(
      storage: InMemoryConnectionStorage(),
      clientFactory: (url, tok) =>
          HubClient(baseUrl: url, token: tok, httpClient: mock),
      enableSse: false,
    );
    store.seedForTest(
      config: const ConnectionConfig(
        hubUrl: 'https://hub.example.com',
        token: 'tok',
      ),
      state: FleetState.fromJson({
        'mode': 'hub',
        'items': const [],
        'notices': [
          {
            'id': 'nt1',
            'kind': 'merged',
            'text': 'PR #415 merged cleanly',
            'machine_id': 'mac-1',
          },
          {
            'id': 'nt2',
            'kind': 'warn',
            'text': 'Mac draining',
            'machine_id': 'mac-1',
          },
        ],
      }),
    );

    await tester.pumpWidget(_wrap(InboxScreen(store: store)));

    expect(find.text('Inbox Zero'), findsOneWidget);
    expect(find.byKey(const Key('inbox_zero_launch_btn')), findsOneWidget);
    expect(find.text('PR #415 merged cleanly'), findsOneWidget);

    await tester.tap(find.byKey(const Key('inbox_clear_visible_notices_btn')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('inbox_clear_notices_confirm')));
    await tester.pumpAndSettle();

    expect(calls, contains('POST /api/notices/nt1/clear'));
    expect(calls, contains('POST /api/notices/nt2/clear'));
  });

  testWidgets('LinearScreen lists issues and opens LinearIssueScreen', (tester) async {
    final mock = MockClient((req) async {
      if (req.url.path == '/api/linear/list') {
        return http.Response(
          jsonEncode({
            'issues': [
              {
                'id': 'lin-1',
                'identifier': 'WBS-15469',
                'title': 'Relay Linear queries through Bridge',
                'state': {'name': 'In Progress', 'type': 'started'},
              },
            ],
          }),
          200,
        );
      }
      if (req.url.path == '/api/linear/issue/WBS-15469') {
        return http.Response(
          jsonEncode({
            'issue': {
              'id': 'lin-1',
              'identifier': 'WBS-15469',
              'title': 'Relay Linear queries through Bridge',
              'description': 'Detailed bridge spec',
              'state': {'name': 'In Progress', 'type': 'started'},
            },
            'comments': [
              {
                'id': 'c1',
                'body': 'Shipped on main',
                'user': {'name': 'Phuc'},
              },
            ],
            'children': const [],
            'attachments': const [],
            'relations': const [],
          }),
          200,
        );
      }
      return http.Response(jsonEncode({'ok': true}), 200);
    });

    final store = FleetStore(
      storage: InMemoryConnectionStorage(),
      clientFactory: (url, tok) =>
          HubClient(baseUrl: url, token: tok, httpClient: mock),
      enableSse: false,
    );
    store.seedForTest(
      config: const ConnectionConfig(
        hubUrl: 'https://hub.example.com',
        token: 'tok',
      ),
      state: FleetState.fromJson(_sampleStateJson()),
    );

    await tester.pumpWidget(_wrap(LinearScreen(store: store)));
    await tester.pumpAndSettle();

    expect(find.text('WBS-15469'), findsOneWidget);
    expect(find.text('Relay Linear queries through Bridge'), findsOneWidget);

    await tester.tap(find.text('Relay Linear queries through Bridge'));
    await tester.pumpAndSettle();

    expect(find.text('Detailed bridge spec'), findsOneWidget);
    expect(find.text('Shipped on main'), findsOneWidget);
    expect(find.byKey(const Key('linear_issue_launch_btn')), findsOneWidget);
  });

  testWidgets('HealthScreen renders KPI strip, Precheck A/B, and approves proposal', (tester) async {
    final calls = <String>[];
    final mock = MockClient((req) async {
      calls.add('${req.method} ${req.url.path}');
      if (req.url.path == '/api/health') {
        return http.Response(
          jsonEncode({
            'lines': [
              {
                'id': 'l1',
                'mission': {'ticket': 'WBS-15442', 'title': 'Worktree fix'},
                'precheck_gate': 'GREEN',
                'precheck_method': 'autogate',
                'precheck': {
                  'surface': 'field',
                  'kind': 'bug',
                  'duration_sec': 300,
                  'bugs_found': 1,
                },
              },
            ],
            'summary': {
              'n': 10,
              'total': 10,
              'enough': false,
              'window_days': 30,
              'strip': [
                {
                  'key': 'first_pass',
                  'label': 'First-pass yield',
                  'value': 80,
                  'unit': '%',
                  'detail': '8 of 10',
                  'series': [1, 1, 0, 1],
                },
              ],
              'failures': const [],
            },
            'evals': const [],
          }),
          200,
        );
      }
      if (req.url.path == '/api/proposals') {
        return http.Response(
          jsonEncode({
            'proposals': [
              {
                'id': 'prop-1',
                'title': 'Skip build on docs-only PRs',
                'why': 'Saves 4m per mission',
                'status': 'needs_review',
              },
            ],
          }),
          200,
        );
      }
      return http.Response(jsonEncode({'ok': true}), 200);
    });

    final store = FleetStore(
      storage: InMemoryConnectionStorage(),
      clientFactory: (url, tok) =>
          HubClient(baseUrl: url, token: tok, httpClient: mock),
      enableSse: false,
    );
    store.seedForTest(
      config: const ConnectionConfig(
        hubUrl: 'https://hub.example.com',
        token: 'tok',
      ),
      state: FleetState.fromJson(_sampleStateJson()),
    );

    await tester.pumpWidget(_wrap(HealthScreen(store: store)));
    await tester.pumpAndSettle();

    expect(find.text('First-pass yield'), findsOneWidget);
    expect(find.text('80%'), findsOneWidget);
    expect(find.text('autogate'), findsOneWidget);
    expect(find.text('wb-ai-check'), findsOneWidget);

    await tester.drag(find.byType(ListView), const Offset(0, -350));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Approve'));
    await tester.tap(find.text('Approve'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('health_proposal_decide_confirm')));
    await tester.pumpAndSettle();

    expect(calls, contains('POST /api/proposals/prop-1/decide'));
  });

  testWidgets('HomeShell renders OTA update banner, triggers install, and dismisses', (tester) async {
    final calls = <String>[];
    String? installedUrl;
    final store = FleetStore(
      storage: InMemoryConnectionStorage(),
      enableSse: false,
      otaUpdater: _FakeOtaUpdater(
        onInstall: (url) => installedUrl = url,
      ),
      clientFactory: (url, tok) => HubClient(
        baseUrl: url,
        token: tok,
        httpClient: MockClient((req) async {
          calls.add('${req.method} ${req.url.path}');
          return http.Response(jsonEncode({'ok': true}), 200);
        }),
      ),
    );
    store.seedForTest(
      config: const ConnectionConfig(
        hubUrl: 'https://hub.example.com',
        token: 'dev-tok',
      ),
      state: _sampleState(),
      availableUpdate: const AppReleaseInfo(
        version: '1.2.1',
        buildNumber: 5,
        downloadPath: '/api/mobile/release/download',
        sha256: 'abc123',
        notes: 'Compact Inbox & OTA',
      ),
    );

    await tester.pumpWidget(_wrap(HomeShell(store: store)));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('ota_update_banner')), findsOneWidget);
    expect(find.text('Update v1.2.1 (5) ready'), findsOneWidget);
    expect(find.text('Compact Inbox & OTA'), findsOneWidget);

    await tester.tap(find.byKey(const Key('ota_install_btn')));
    await tester.pumpAndSettle();
    expect(installedUrl, 'https://hub.example.com/api/mobile/release/download');

    await tester.tap(find.byKey(const Key('ota_dismiss_btn')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('ota_update_banner')), findsNothing);
  });

  testWidgets('MissionsScreen filters Epics tab and opens EpicDetailScreen responsively on phone (320px) and desktop (1280px)', (tester) async {
    final calls = <String>[];
    final epicDetailPayload = {
      'epic': {
        'repo_slug': 'app',
        'id': 'ep-1',
        'ticket': 'EPIC-42',
        'title': 'Cloud Fleet Hub & Companion Mobile App',
        'status': 'building',
        'merged': 1,
        'waits': 1,
        'autopilot': false,
        'terminal': false,
        'children': [
          {
            'id': 'm1',
            'ticket': 'WBS-101',
            'title': 'Add OAuth middleware',
            'stage': 'review',
            'merged': false,
            'waits_for': ['m0'],
            'waiting': true,
            'terminal': false,
          },
          {
            'id': 'm0',
            'ticket': 'WBS-100',
            'title': 'Base ETag sync',
            'stage': 'done',
            'merged': true,
            'waits_for': [],
            'waiting': false,
            'terminal': true,
          },
        ],
        'machine_id': 'mac-1',
        'machine_name': 'MacBook Pro',
      },
      'events': [
        {'at': '16:10', 'text': 'Build order resolved into 2 waves'},
      ],
      'order': {
        'ready': true,
        'waits': [
          {'from': 'm1', 'to': 'm0', 'why': 'Needs ETag state sync'},
        ],
      },
      'waves': {'m0': 1, 'm1': 2},
      'artifacts': [
        {
          'label': 'order page',
          'kind': 'path',
          'value': '/files/app/ep-1/order.html',
          'previewable': true,
          'format': 'html',
        },
      ],
    };

    final mock = MockClient((req) async {
      calls.add('${req.method} ${req.url.path}');
      if (req.url.path == '/api/epics/app/ep-1') {
        return http.Response(jsonEncode(epicDetailPayload), 200);
      }
      if (req.url.path == '/api/epics/app/ep-1/autopilot') {
        (epicDetailPayload['epic'] as Map<String, dynamic>)['autopilot'] = true;
        return http.Response(jsonEncode({'ok': true, 'autopilot': true}), 200);
      }
      if (req.url.path == '/api/state') {
        return http.Response(jsonEncode(_sampleStateJson()), 200);
      }
      return http.Response(jsonEncode({'ok': true}), 200);
    });

    final stateJson = _sampleStateJson();
    stateJson['epics'] = [epicDetailPayload['epic']];

    final store = FleetStore(
      storage: InMemoryConnectionStorage(),
      clientFactory: (url, tok) =>
          HubClient(baseUrl: url, token: tok, httpClient: mock),
      enableSse: false,
    );
    store.seedForTest(
      config: const ConnectionConfig(
        hubUrl: 'https://hub.example.com',
        token: 'tok',
      ),
      state: FleetState.fromJson(stateJson),
    );

    // 1. Narrow phone viewport (320x700) — verify zero overflow & Epics filter tab
    tester.view.physicalSize = const Size(320, 700);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(() {
      tester.view.resetPhysicalSize();
      tester.view.resetDevicePixelRatio();
    });

    await tester.pumpWidget(_wrap(MissionsScreen(store: store)));
    await tester.pumpAndSettle();

    expect(find.text('Epics (1)'), findsOneWidget);
    await tester.ensureVisible(find.text('Epics (1)'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Epics (1)'));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('epic_card_ep-1')), findsOneWidget);
    await tester.tap(find.byKey(const Key('epic_card_ep-1')));
    await tester.pumpAndSettle();

    expect(find.byType(EpicDetailScreen), findsOneWidget);
    expect(find.text('Cloud Fleet Hub & Companion Mobile App'), findsOneWidget);
    expect(find.text('WAVE 1 · 1 mission'), findsOneWidget);
    expect(find.text('WAVE 2 · 1 mission'), findsOneWidget);
    expect(find.textContaining('Needs ETag state sync'), findsOneWidget);
    expect(find.byKey(const Key('epic_autopilot_toggle')), findsOneWidget);
    expect(find.byKey(const Key('epic_order_page_btn')), findsOneWidget);
    expect(tester.takeException(), isNull);

    // Toggle Autopilot
    await tester.tap(find.byKey(const Key('epic_autopilot_toggle')));
    await tester.pumpAndSettle();
    expect(calls, contains('POST /api/epics/app/ep-1/autopilot'));

    // 2. Wide desktop viewport (1280x900) — verify 2-column & horizontal waves
    tester.view.physicalSize = const Size(1280, 900);
    await tester.pumpAndSettle();

    expect(find.text('WAVE 1 · 1'), findsOneWidget);
    expect(find.text('WAVE 2 · 1'), findsOneWidget);
    expect(find.byKey(const Key('epic_artifacts_section')), findsOneWidget);
    expect(find.byKey(const Key('epic_activity_section')), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('CoordinatorChatScreen renders thread and sends a message', (
    tester,
  ) async {
    String? sentText;
    final state = _sampleStateJson()
      ..['coordinator_chat'] = {
        'updated': '2026-12-19T12:00:00Z',
        'discussing': false,
        'thread': [
          {
            'id': 'cc-1',
            'role': 'user',
            'text': 'Any blockers?',
            'status': 'sent',
          },
          {
            'id': 'cc-2',
            'role': 'agent',
            'text': 'No blockers right now.',
          },
        ],
      };

    final mockClient = MockClient((req) async {
      if (req.url.path == '/api/state') {
        return http.Response(
          jsonEncode(state),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      if (req.url.path == '/api/coordinator/chat' && req.method == 'POST') {
        final body = jsonDecode(req.body) as Map<String, dynamic>;
        sentText = body['text'] as String?;
        final cc = Map<String, dynamic>.from(
          state['coordinator_chat'] as Map<String, dynamic>,
        );
        cc['thread'] = [
          ...(cc['thread'] as List),
          {
            'id': 'cc-3',
            'role': 'user',
            'text': sentText,
            'status': 'sent',
          },
        ];
        cc['discussing'] = true;
        state['coordinator_chat'] = cc;
        return http.Response(
          jsonEncode({'ok': true, 'chat': cc}),
          200,
          headers: {'content-type': 'application/json'},
        );
      }
      return http.Response('{}', 200);
    });

    final store = FleetStore(
      storage: InMemoryConnectionStorage(),
      clientFactory: (url, tok) =>
          HubClient(baseUrl: url, token: tok, httpClient: mockClient),
      enableSse: false,
    );
    store.seedForTest(
      config: const ConnectionConfig(
        hubUrl: 'https://hub.example',
        token: 'tok',
      ),
      state: FleetState.fromJson(state),
    );

    await tester.pumpWidget(_wrap(CoordinatorChatScreen(store: store)));
    await tester.pumpAndSettle();

    expect(find.text('Coordinator Chat'), findsOneWidget);
    expect(find.text('Any blockers?'), findsOneWidget);
    expect(find.text('No blockers right now.'), findsOneWidget);

    await tester.enterText(
      find.byKey(const Key('coord_chat_input')),
      'Start WBS-900',
    );
    await tester.tap(find.byKey(const Key('coord_chat_send_btn')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pump(const Duration(milliseconds: 300));

    expect(sentText, 'Start WBS-900');
    expect(find.text('Start WBS-900'), findsOneWidget);
    // Scroll down in case the ListView hadn't scrolled to show the spinner row yet.
    expect(store.state.coordinatorChat.discussing, isTrue);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'InboxScreen & MissionsScreen surface awaiting-command PRs with inline Merge',
      (tester) async {
    Map<String, dynamic>? mergePayload;
    final stateJson = <String, dynamic>{
      'mode': 'hub',
      'machines': [
        {'id': 'mac-1', 'name': 'MacBook Pro', 'status': 'online'},
      ],
      'items': <dynamic>[],
      'workers': <dynamic>[],
      'missions': [
        {
          'repo_slug': 'app',
          'id': 'm-ready',
          'ticket': 'WBS-501',
          'title': 'Ready PR waiting for merge',
          'stage': 'ready',
          'pr': {'number': 88, 'url': 'https://github.com/org/repo/pull/88'},
          'greptile': '5/5',
          'machine_id': 'mac-1',
          'machine_name': 'MacBook Pro',
          'awaiting_command': {
            'kind': 'merge',
            'label': 'Ready to merge',
            'can_merge': true,
            'reason': 'ready: risk Low; merge when you like',
          },
        },
        {
          'repo_slug': 'app',
          'id': 'm-build',
          'ticket': 'WBS-502',
          'title': 'Active build mission',
          'stage': 'build',
          'machine_id': 'mac-1',
          'machine_name': 'MacBook Pro',
          'awaiting_command': null,
        },
      ],
      'notices': <dynamic>[],
      'queue': <dynamic>[],
    };

    final mock = MockClient((req) async {
      if (req.url.path == '/api/missions/app/m-ready/action' &&
          req.method == 'POST') {
        mergePayload = jsonDecode(req.body) as Map<String, dynamic>;
        return http.Response(jsonEncode({'ok': true}), 200);
      }
      if (req.url.path == '/api/state') {
        return http.Response(jsonEncode(stateJson), 200);
      }
      return http.Response('{}', 200);
    });

    final store = FleetStore(
      storage: InMemoryConnectionStorage(),
      clientFactory: (url, tok) =>
          HubClient(baseUrl: url, token: tok, httpClient: mock),
      enableSse: false,
    );
    store.seedForTest(
      config: const ConnectionConfig(
        hubUrl: 'https://hub.example.com',
        token: 'tok',
      ),
      state: FleetState.fromJson(stateJson),
    );

    // 1. InboxScreen shows Ready for Your Command with inline Merge
    await tester.pumpWidget(_wrap(InboxScreen(store: store)));
    await tester.pumpAndSettle();

    expect(
      find.byKey(const Key('inbox_awaiting_command_section')),
      findsOneWidget,
    );
    expect(find.text('Ready for Your Command'), findsOneWidget);
    expect(find.text('Ready to merge'), findsOneWidget);
    expect(find.byKey(const Key('mission_quick_merge_m-ready')), findsOneWidget);

    // Tap inline Merge and confirm
    await tester.tap(find.byKey(const Key('mission_quick_merge_m-ready')));
    await tester.pumpAndSettle();
    expect(find.text('Merge PR #88'), findsOneWidget);

    await tester.tap(find.byKey(const Key('confirm_merge_btn_m-ready')));
    await tester.pumpAndSettle();
    expect(mergePayload?['action'], 'merge');
    expect(mergePayload?['method'], 'squash');
    expect(mergePayload?['machine_id'], 'mac-1');

    // 2. MissionsScreen shows Awaiting filter and Awaiting Command group
    await tester.pumpWidget(_wrap(MissionsScreen(store: store)));
    await tester.pumpAndSettle();

    expect(find.text('Awaiting (1)'), findsOneWidget);
    expect(find.text('Awaiting Command'), findsOneWidget);

    await tester.tap(find.text('Awaiting (1)'));
    await tester.pumpAndSettle();
    expect(find.text('Ready PR waiting for merge'), findsOneWidget);
    expect(find.text('Active build mission'), findsNothing);
    expect(tester.takeException(), isNull);
  });
}

class _FakeOtaUpdater implements OtaUpdater {
  _FakeOtaUpdater({required this.onInstall});

  final ValueChanged<String> onInstall;

  @override
  Future<InstalledAppVersion?> getInstalledVersion() async =>
      const InstalledAppVersion(versionName: '1.2.0', buildNumber: 4);

  @override
  Future<OtaInstallOutcome> downloadAndInstall({
    required String url,
    required String token,
    String? sha256,
    ValueChanged<int>? onProgress,
  }) async {
    onProgress?.call(50);
    onInstall(url);
    return OtaInstallOutcome.installing;
  }
}
