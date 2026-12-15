import 'dart:convert';

import 'package:fleet_mobile/api/hub_client.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  group('HubClient', () {
    test('pairExchange posts code/name/platform and parses device token', () async {
      late http.Request captured;
      final mock = MockClient((req) async {
        captured = req;
        return http.Response(
          jsonEncode({
            'device_id': 'dev_abc123',
            'device_token': 'tok_secret_999',
            'api_version': 1,
          }),
          200,
          headers: {'content-type': 'application/json'},
        );
      });

      final res = await HubClient.pairExchange(
        hubUrl: 'https://hub.example.com/',
        code: 'ABCD1234',
        name: 'My iPhone',
        platform: 'ios',
        httpClient: mock,
      );

      expect(captured.method, 'POST');
      expect(captured.url.toString(), 'https://hub.example.com/api/mobile/pair/exchange');
      final body = jsonDecode(captured.body) as Map<String, dynamic>;
      expect(body['code'], 'ABCD1234');
      expect(body['name'], 'My iPhone');
      expect(body['platform'], 'ios');
      expect(res.deviceId, 'dev_abc123');
      expect(res.deviceToken, 'tok_secret_999');
    });

    test('fetchState caches ETag and handles 304 Not Modified', () async {
      var calls = 0;
      String? receivedIfNoneMatch;
      final mock = MockClient((req) async {
        calls++;
        receivedIfNoneMatch = req.headers['If-None-Match'];
        expect(req.headers['Authorization'], 'Bearer my-token');
        expect(req.headers['X-Inbox-Token'], 'my-token');
        if (calls == 1) {
          return http.Response(
            jsonEncode({'mode': 'hub', 'machines': [], 'missions': []}),
            200,
            headers: {
              'content-type': 'application/json',
              'etag': 'W/"state-v1"',
            },
          );
        }
        return http.Response('', 304);
      });

      final client = HubClient(
        baseUrl: 'https://hub.example.com',
        token: 'my-token',
        httpClient: mock,
      );

      final first = await client.fetchState();
      expect(first.notModified, isFalse);
      expect(first.state?.mode, 'hub');
      expect(first.etag, 'W/"state-v1"');

      final second = await client.fetchState();
      expect(receivedIfNoneMatch, 'W/"state-v1"');
      expect(second.notModified, isTrue);
      expect(second.state, isNull);
    });

    test('answerEscalation, launchMission, transferMission, drain, queue assign, scheduler', () async {
      final calls = <({String method, String path, Map<String, dynamic> body})>[];
      final mock = MockClient((req) async {
        final decoded = req.body.isEmpty
            ? <String, dynamic>{}
            : jsonDecode(req.body) as Map<String, dynamic>;
        calls.add((method: req.method, path: req.url.path, body: decoded));
        return http.Response(jsonEncode({'ok': true}), 200);
      });

      final client = HubClient(
        baseUrl: 'https://hub.example.com',
        token: 'tok',
        httpClient: mock,
      );

      await client.answerEscalation('item-1', 'Approve', machineId: 'mac-1');
      await client.launchMission(
        machineId: '__queue__',
        ticket: 'WBS-10',
        repo: '/repos/app',
        autopilot: true,
        mode: 'plan',
      );
      await client.transferMission(
        'app',
        'm1',
        toMachineId: 'mac-2',
        fromMachineId: 'mac-1',
      );
      await client.retryMission('app', 'm1', stage: 'build');
      await client.fixMission('app', 'm1', text: 'Fix edge case', machineId: 'mac-1');
      await client.messageMission('app', 'm1', text: 'Did tests pass?', mode: 'ask', machineId: 'mac-1');
      await client.missionAction('app', 'm1', action: 'merge', method: 'squash', machineId: 'mac-1');
      await client.setMachineDrain('mac-1', draining: true, checkpoint: true);
      await client.assignQueuedMission('q_1', machineId: 'mac-2');
      await client.cancelQueuedMission('q_2');
      await client.updateScheduler(enabled: true, policy: 'least_loaded');

      expect(calls.map((c) => '${c.method} ${c.path}').toList(), [
        'POST /api/items/item-1/answer',
        'POST /api/launch',
        'POST /api/missions/app/m1/transfer',
        'POST /api/missions/app/m1/retry',
        'POST /api/missions/app/m1/fix',
        'POST /api/missions/app/m1/message',
        'POST /api/missions/app/m1/action',
        'POST /api/fleet/machines/mac-1/drain',
        'POST /api/fleet/queue/q_1/assign',
        'POST /api/fleet/queue/q_2/cancel',
        'POST /api/fleet/scheduler',
      ]);

      expect(calls[0].body, {'text': 'Approve', 'machine_id': 'mac-1'});
      expect(calls[1].body['machine_id'], '__queue__');
      expect(calls[1].body['ticket'], 'WBS-10');
      expect(calls[2].body, {'to_machine_id': 'mac-2', 'from_machine_id': 'mac-1'});
      expect(calls[3].body, {'stage': 'build'});
      expect(calls[4].body, {'text': 'Fix edge case', 'machine_id': 'mac-1'});
      expect(calls[5].body, {'text': 'Did tests pass?', 'mode': 'ask', 'machine_id': 'mac-1'});
      expect(calls[6].body, {'action': 'merge', 'method': 'squash', 'machine_id': 'mac-1'});
      expect(calls[7].body, {'draining': true, 'checkpoint': true});
      expect(calls[8].body, {'machine_id': 'mac-2'});
      expect(calls[10].body, {'enabled': true, 'policy': 'least_loaded'});
    });

    test('throws HubApiException on 403 / 409 responses', () async {
      final mock = MockClient((_) async {
        return http.Response(
          jsonEncode({'error': 'machine_draining', 'message': 'Mac is draining'}),
          409,
        );
      });

      final client = HubClient(
        baseUrl: 'https://hub.example.com',
        token: 'tok',
        httpClient: mock,
      );

      expect(
        () => client.launchMission(machineId: 'mac-1', ticket: 'T-1', repo: 'app'),
        throwsA(
          isA<HubApiException>()
              .having((e) => e.statusCode, 'statusCode', 409)
              .having((e) => e.error, 'error', 'machine_draining'),
        ),
      );
    });

    test('fetchMissionArtifact detects HTML vs plain text content-type', () async {
      final mock = MockClient((req) async {
        final idx = req.url.queryParameters['idx'];
        if (idx == '0') {
          return http.Response(
            '<h1>Plan</h1>',
            200,
            headers: {'content-type': 'text/html; charset=utf-8'},
          );
        }
        return http.Response(
          '# Mission Brief',
          200,
          headers: {'content-type': 'text/plain; charset=utf-8'},
        );
      });

      final client = HubClient(
        baseUrl: 'https://hub.example.com',
        token: 'tok',
        httpClient: mock,
      );

      final html = await client.fetchMissionArtifact('app', 'm1', 0);
      expect(html.isHtml, isTrue);
      expect(html.content, '<h1>Plan</h1>');

      final md = await client.fetchMissionArtifact('app', 'm1', 1);
      expect(md.isHtml, isFalse);
      expect(md.content, '# Mission Brief');
    });

    test('Linear, Notices, Health, and Proposals endpoints send expected requests', () async {
      final requests = <String>[];
      final mock = MockClient((req) async {
        requests.add('${req.method} ${req.url.path}?${req.url.query}');
        if (req.url.path == '/api/linear/list') {
          return http.Response(
            jsonEncode({
              'issues': [
                {'id': '1', 'identifier': 'WBS-10', 'title': 'Linear item'},
              ],
            }),
            200,
          );
        }
        if (req.url.path == '/api/linear/search') {
          return http.Response(
            jsonEncode({
              'issues': [
                {'id': '2', 'identifier': 'WBS-11', 'title': 'Search hit'},
              ],
            }),
            200,
          );
        }
        if (req.url.path == '/api/linear/issue/WBS-10') {
          return http.Response(
            jsonEncode({
              'issue': {'id': '1', 'identifier': 'WBS-10', 'title': 'Linear item'},
              'comments': const [],
            }),
            200,
          );
        }
        if (req.url.path == '/api/health') {
          return http.Response(
            jsonEncode({
              'lines': const [],
              'summary': {'n': 0, 'total': 0, 'strip': const [], 'failures': const []},
              'evals': const [],
            }),
            200,
          );
        }
        if (req.url.path == '/api/proposals') {
          return http.Response(
            jsonEncode({
              'proposals': [
                {'id': 'p1', 'title': 'Skip docs build', 'status': 'needs_review'},
              ],
            }),
            200,
          );
        }
        return http.Response(jsonEncode({'ok': true}), 200);
      });

      final client = HubClient(
        baseUrl: 'https://hub.example.com',
        token: 'tok',
        httpClient: mock,
      );

      final list = await client.fetchLinearList(filter: 'open', refresh: true);
      expect(list.issues.single.displayKey, 'WBS-10');

      final search = await client.searchLinearIssues('WBS-11');
      expect(search.issues.single.displayKey, 'WBS-11');

      final detail = await client.fetchLinearIssue('WBS-10');
      expect(detail.issue.title, 'Linear item');

      await client.clearNotice('n1', machineId: 'mac-1');
      final health = await client.fetchHealth();
      expect(health.summary.n, 0);

      final props = await client.fetchProposals();
      expect(props.single.id, 'p1');

      await client.decideProposal('p1', 'approved', note: 'LGTM');

      expect(requests.any((r) => r.startsWith('GET /api/linear/list?')), isTrue);
      expect(requests.any((r) => r.startsWith('GET /api/linear/search?')), isTrue);
      expect(requests.any((r) => r.startsWith('GET /api/linear/issue/WBS-10?')), isTrue);
      expect(requests.any((r) => r.startsWith('POST /api/notices/n1/clear?')), isTrue);
      expect(requests.any((r) => r.startsWith('GET /api/health?')), isTrue);
      expect(requests.any((r) => r.startsWith('GET /api/proposals?')), isTrue);
      expect(requests.any((r) => r.startsWith('POST /api/proposals/p1/decide?')), isTrue);
    });

    test('Epic detail, artifact, and autopilot endpoints send expected requests', () async {
      final requests = <String>[];
      Map<String, dynamic>? lastBody;
      final mock = MockClient((req) async {
        requests.add('${req.method} ${req.url.path}?${req.url.query}');
        if (req.body.isNotEmpty) {
          lastBody = jsonDecode(req.body) as Map<String, dynamic>;
        }
        if (req.url.path == '/api/epics/app/ep-1') {
          return http.Response(
            jsonEncode({
              'epic': {
                'repo_slug': 'app',
                'id': 'ep-1',
                'ticket': 'EPIC-1',
                'title': 'Auth Epic',
                'status': 'building',
                'merged': 1,
                'waits': 0,
                'children': [
                  {'id': 'm1', 'ticket': 'WBS-1', 'stage': 'done', 'merged': true},
                ],
              },
              'events': const [],
              'order': {'ready': true, 'waits': const []},
              'waves': {'m1': 1},
              'artifacts': [
                {
                  'label': 'order page',
                  'kind': 'path',
                  'value': '/files/app/ep-1/order.html',
                  'previewable': true,
                  'format': 'html',
                },
              ],
            }),
            200,
          );
        }
        if (req.url.path == '/api/epics/app/ep-1/artifact') {
          return http.Response(
            '<h1>Order</h1>',
            200,
            headers: {'content-type': 'text/html; charset=utf-8'},
          );
        }
        return http.Response(jsonEncode({'ok': true, 'autopilot': true}), 200);
      });

      final client = HubClient(
        baseUrl: 'https://hub.example.com',
        token: 'tok',
        httpClient: mock,
      );

      final detail = await client.fetchEpicDetail('app', 'ep-1', machineId: 'mac-1');
      expect(detail.epic.displayTitle, 'Auth Epic');
      expect(detail.waves['m1'], 1);

      final artifact = await client.fetchEpicArtifact('app', 'ep-1', 0, machineId: 'mac-1');
      expect(artifact.isHtml, isTrue);
      expect(artifact.content, '<h1>Order</h1>');

      await client.setEpicAutopilot('app', 'ep-1', autopilot: true, machineId: 'mac-1');
      expect(lastBody?['autopilot'], isTrue);
      expect(lastBody?['machine_id'], 'mac-1');

      expect(requests, contains('GET /api/epics/app/ep-1?machine=mac-1'));
      expect(requests, contains('GET /api/epics/app/ep-1/artifact?idx=0&machine=mac-1'));
      expect(requests, contains('POST /api/epics/app/ep-1/autopilot?'));
    });

    test('fetchItemDetail retries once on transient ClientException abort', () async {
      var attempts = 0;
      final mock = MockClient((req) async {
        attempts++;
        if (attempts == 1) {
          throw http.ClientException(
            'Software caused connection abort',
            req.url,
          );
        }
        return http.Response(
          '<h1>Owner Page</h1>',
          200,
          headers: {'content-type': 'text/html; charset=utf-8'},
        );
      });

      final client = HubClient(
        baseUrl: 'https://hub.example.com',
        token: 'tok',
        httpClient: mock,
      );

      final detail = await client.fetchItemDetail(
        'item-70',
        machineId: 'Phucs-MacBook-Pro',
      );
      expect(attempts, 2);
      expect(detail.isHtml, isTrue);
      expect(detail.content, '<h1>Owner Page</h1>');
    });
  });
}
