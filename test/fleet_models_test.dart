import 'package:fleet_mobile/models/fleet_models.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('FleetState.fromJson', () {
    test('parses complete Hub /api/state payload accurately', () {
      final state = FleetState.fromJson({
        'mode': 'hub',
        'generated': '2026-12-10T21:00:00Z',
        'machines': [
          {
            'id': 'mac-1',
            'name': 'MacBook Pro',
            'hostname': 'mbp.local',
            'platform': 'darwin',
            'status': 'online',
            'status_hint': 'online',
            'last_seen': '2026-12-10T20:59:55Z',
            'last_seen_age_sec': 5,
            'max_missions': 4,
            'active_missions': 2,
            'open_escalations': 1,
            'repos': [
              {'name': 'app', 'path': '/Users/phuc/app'},
            ],
          },
          {
            'id': 'mac-2',
            'name': 'Mac Studio',
            'status': 'draining',
            'active_missions': 1,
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
            'attention': 'Approve approach',
            'pr': {'number': 42, 'url': 'https://github.com/org/app/pull/42'},
            'stages_order': ['plan', 'build', 'review'],
            'stages_summary': {
              'plan': {'status': 'done'},
              'build': {'status': 'done'},
              'review': {'status': 'waiting_user', 'rounds': 2},
            },
            'terminal': false,
            'autopilot': true,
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
            'title': 'Q4 Auth Epic',
            'stage': 'build',
            'missions': ['m1', 'm2'],
            'machine_id': 'mac-1',
            'machine_name': 'MacBook Pro',
          },
        ],
        'items': [
          {
            'id': 'item-1',
            'station': 'review',
            'mission': {
              'repo_slug': 'app',
              'id': 'm1',
              'ticket': 'WBS-15469',
              'title': 'Auth refactor',
            },
            'question': 'Approve approach for auth refactor?',
            'options': ['Approve', 'Request changes'],
            'recommendation': 'Approve',
            'detail_path': '/tmp/detail.html',
            'status': 'open',
            'machine_id': 'mac-1',
            'machine_name': 'MacBook Pro',
            'machine_status': 'online',
          },
        ],
        'queue': [
          {
            'id': 'q_1',
            'ticket': 'WBS-999',
            'repo': '/Users/phuc/app',
            'status': 'queued',
            'autopilot': true,
            'mode': 'plan',
            'priority': 10,
          },
        ],
        'scheduler': {
          'enabled': true,
          'policy': 'round_robin',
          'default_max_missions': 5,
          'preferred_machine_id': 'mac-1',
        },
        'coordinator': {
          'status': 'live',
          'online_machines': 2,
          'total_machines': 2,
          'active_workers': 3,
        },
      });

      expect(state.mode, 'hub');
      expect(state.machines, hasLength(2));
      expect(state.machines.first.isOnline, isTrue);
      expect(state.machines.first.repos.single.name, 'app');
      expect(state.machines[1].isDraining, isTrue);

      expect(state.missions.single.ticket, 'WBS-15469');
      expect(state.missions.single.prNumber, 42);
      expect(state.missions.single.autopilot, isTrue);
      expect(state.missions.single.waiting, isTrue);
      expect(state.missions.single.stagesSummary['review']?.rounds, 2);

      expect(state.epics.single.missionsCount, 2);
      expect(state.openEscalationCount, 1);
      expect(state.items.single.options, ['Approve', 'Request changes']);
      expect(state.items.single.recommendation, 'Approve');
      expect(state.items.single.hasDetail, isTrue);

      expect(state.queue.single.displayLabel, 'WBS-999');
      expect(state.scheduler.enabled, isTrue);
      expect(state.scheduler.policy, 'round_robin');
      expect(state.coordinator.onlineMachines, 2);
    });

    test('defensively handles empty, null, and wrong-typed JSON fields', () {
      final state = FleetState.fromJson({
        'mode': null,
        'machines': 'not-a-list',
        'missions': [
          {'id': 123, 'waiting': 'true', 'autopilot': 1, 'pr': 'invalid'},
        ],
        'items': [
          {'id': null, 'options': 'bad', 'mission': null},
        ],
        'scheduler': {'policy': 'unknown_policy', 'enabled': 'false'},
      });

      expect(state.mode, 'hub');
      expect(state.machines, isEmpty);
      expect(state.missions.single.id, '123');
      expect(state.missions.single.waiting, isTrue);
      expect(state.missions.single.autopilot, isTrue);
      expect(state.items.single.options, isEmpty);
      expect(state.scheduler.policy, 'least_loaded');
      expect(state.scheduler.enabled, isFalse);
    });
  });

  group('MissionDetail.fromJson', () {
    test('parses timeline bars, bands, ticks, and artifacts', () {
      final detail = MissionDetail.fromJson({
        'mission': {'repo_slug': 'app', 'id': 'm1', 'stage': 'build'},
        'events': [
          {'at': '2026-12-10T20:00:00Z', 'text': 'Started build'},
        ],
        'artifacts': [
          {
            'label': 'QA handoff',
            'kind': 'path',
            'value': '/files/qa-handoff.html',
            'previewable': true,
            'format': 'html',
          },
          {
            'label': 'mission brief',
            'kind': 'path',
            'value': '/files/mission.md',
            'previewable': true,
            'format': 'text',
          },
        ],
        'timeline': {
          'height': 240,
          'columns': [
            {'role': 'planner', 'slots': 1},
            {'role': 'build', 'slots': 2},
          ],
          'bars': [
            {
              'role': 'build',
              'slot': 0,
              'name': 'impl-1',
              'y1': 20,
              'y2': 110,
              'open': true,
              'duration': '12 m',
            },
          ],
          'bands': [
            {
              'kind': 'wait',
              'y1': 110,
              'y2': 146,
              'label': 'waiting for you · 25 m',
            },
          ],
          'ticks': [
            {'y': 8, 'label': '20:00'},
          ],
        },
        'git': {'branch': 'feat/auth', 'base_branch': 'main'},
      });

      expect(detail.artifacts, hasLength(2));
      expect(detail.artifacts[0].isHtml, isTrue);
      expect(detail.artifacts[0].index, 0);
      expect(detail.artifacts[1].isHtml, isFalse);
      expect(detail.artifacts[1].index, 1);
      expect(detail.timeline.height, 240);
      expect(detail.timeline.columns, hasLength(2));
      expect(detail.timeline.bars.single.role, 'build');
      expect(detail.timeline.bars.single.open, isTrue);
      expect(detail.timeline.bands.single.kind, 'wait');
      expect(detail.timeline.ticks.single.label, '20:00');
      expect(detail.git.branch, 'feat/auth');
    });
  });
}
