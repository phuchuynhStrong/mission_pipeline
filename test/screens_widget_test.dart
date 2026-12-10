import 'dart:convert';

import 'package:fleet_mobile/api/hub_client.dart';
import 'package:fleet_mobile/models/fleet_models.dart';
import 'package:fleet_mobile/screens/fleet_screen.dart';
import 'package:fleet_mobile/screens/inbox_screen.dart';
import 'package:fleet_mobile/screens/mission_detail_screen.dart';
import 'package:fleet_mobile/screens/missions_screen.dart';
import 'package:fleet_mobile/screens/pair_screen.dart';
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

  testWidgets('InboxScreen renders escalation and submits Answer', (tester) async {
    final calls = <String>[];
    final store = _makeStore(recordedRequests: calls);

    await tester.pumpWidget(_wrap(InboxScreen(store: store)));

    expect(find.text('Approve approach for auth refactor?'), findsOneWidget);
    expect(find.text('Recommended: Approve'), findsOneWidget);
    expect(find.text('MacBook Pro'), findsOneWidget);

    await tester.tap(find.text('Approve'));
    await tester.pump();
    await tester.tap(find.byKey(const Key('inbox_answer_btn_esc-1')));
    await tester.pumpAndSettle();

    expect(calls, contains('POST /api/items/esc-1/answer'));
  });

  testWidgets('MissionsScreen renders queue banner, missions, and Launch Sheet', (tester) async {
    final calls = <String>[];
    final store = _makeStore(recordedRequests: calls);

    await tester.pumpWidget(_wrap(MissionsScreen(store: store)));

    expect(find.text('Pending Fleet Queue (1)'), findsOneWidget);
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

    await tester.scrollUntilVisible(
      find.byKey(const Key('detail_transfer_btn')),
      -200,
      scrollable: find.byType(Scrollable).first,
    );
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
}
