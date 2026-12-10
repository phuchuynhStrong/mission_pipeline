import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import '../state/fleet_store.dart';

enum _PairMethod { pairingCode, directToken }

/// Connects the mobile app to a Cloud Fleet Hub via 8-char Pairing Code OR direct Hub URL + Token.
class PairScreen extends StatefulWidget {
  const PairScreen({super.key, required this.store});

  final FleetStore store;

  @override
  State<PairScreen> createState() => _PairScreenState();
}

class _PairScreenState extends State<PairScreen> {
  final _formKey = GlobalKey<FormState>();
  final _hubUrlController = TextEditingController();
  final _codeController = TextEditingController();
  final _deviceNameController = TextEditingController(text: 'Fleet Mobile');
  final _tokenController = TextEditingController();

  _PairMethod _method = _PairMethod.pairingCode;
  bool _obscureToken = true;

  @override
  void dispose() {
    _hubUrlController.dispose();
    _codeController.dispose();
    _deviceNameController.dispose();
    _tokenController.dispose();
    super.dispose();
  }

  String _platformName() {
    switch (defaultTargetPlatform) {
      case TargetPlatform.iOS:
        return 'ios';
      case TargetPlatform.android:
        return 'android';
      case TargetPlatform.macOS:
        return 'macos';
      default:
        return 'mobile';
    }
  }

  Future<void> _submit() async {
    if (!(_formKey.currentState?.validate() ?? false)) return;
    final url = _hubUrlController.text.trim();
    try {
      if (_method == _PairMethod.pairingCode) {
        await widget.store.pairWithCode(
          hubUrl: url,
          code: _codeController.text.trim(),
          deviceName: _deviceNameController.text.trim(),
          platform: _platformName(),
        );
      } else {
        await widget.store.connectDirect(
          hubUrl: url,
          token: _tokenController.text.trim(),
        );
      }
    } catch (_) {
      // Error is stored on FleetStore and rendered inline.
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: widget.store,
      builder: (context, _) {
        final store = widget.store;
        final scheme = Theme.of(context).colorScheme;
        return Scaffold(
          body: SafeArea(
            child: Center(
              child: SingleChildScrollView(
                padding: const EdgeInsets.all(24),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 440),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Icon(
                        Icons.hub_rounded,
                        size: 52,
                        color: scheme.primary,
                      ),
                      const SizedBox(height: 12),
                      Text(
                        'Fleet Hub Mobile',
                        textAlign: TextAlign.center,
                        style: Theme.of(context).textTheme.headlineSmall?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      const SizedBox(height: 6),
                      Text(
                        'Connect to your Mission Pipeline Cloud Fleet Hub to answer escalations, monitor missions, and manage connected Macs.',
                        textAlign: TextAlign.center,
                        style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                          color: scheme.onSurfaceVariant,
                        ),
                      ),
                      const SizedBox(height: 24),
                      SegmentedButton<_PairMethod>(
                        segments: const [
                          ButtonSegment(
                            value: _PairMethod.pairingCode,
                            label: Text('Pairing Code'),
                            icon: Icon(Icons.qr_code_2),
                          ),
                          ButtonSegment(
                            value: _PairMethod.directToken,
                            label: Text('Direct Token'),
                            icon: Icon(Icons.key_rounded),
                          ),
                        ],
                        selected: {_method},
                        onSelectionChanged: store.loading
                            ? null
                            : (next) {
                                store.clearError();
                                setState(() => _method = next.first);
                              },
                      ),
                      const SizedBox(height: 20),
                      Card(
                        child: Padding(
                          padding: const EdgeInsets.all(18),
                          child: Form(
                            key: _formKey,
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.stretch,
                              children: [
                                TextFormField(
                                  key: const Key('pair_hub_url_field'),
                                  controller: _hubUrlController,
                                  keyboardType: TextInputType.url,
                                  autocorrect: false,
                                  decoration: const InputDecoration(
                                    labelText: 'Hub URL',
                                    hintText: 'https://hub.example.com',
                                    prefixIcon: Icon(Icons.link),
                                  ),
                                  validator: (value) {
                                    final v = value?.trim() ?? '';
                                    if (v.isEmpty) return 'Enter your Hub URL';
                                    final uri = Uri.tryParse(v);
                                    if (uri == null ||
                                        !(uri.isScheme('http') ||
                                            uri.isScheme('https')) ||
                                        uri.host.isEmpty) {
                                      return 'Enter a valid http:// or https:// URL';
                                    }
                                    return null;
                                  },
                                ),
                                const SizedBox(height: 14),
                                if (_method == _PairMethod.pairingCode) ...[
                                  TextFormField(
                                    key: const Key('pair_code_field'),
                                    controller: _codeController,
                                    autocorrect: false,
                                    textCapitalization:
                                        TextCapitalization.characters,
                                    decoration: const InputDecoration(
                                      labelText: '8-Char Pairing Code',
                                      hintText: 'ABCD1234',
                                      prefixIcon: Icon(Icons.pin_outlined),
                                    ),
                                    validator: (value) {
                                      final v = value?.trim() ?? '';
                                      if (v.length < 4) {
                                        return 'Enter the pairing code from the Hub dashboard';
                                      }
                                      return null;
                                    },
                                  ),
                                  const SizedBox(height: 14),
                                  TextFormField(
                                    key: const Key('pair_device_name_field'),
                                    controller: _deviceNameController,
                                    decoration: const InputDecoration(
                                      labelText: 'Device Name',
                                      hintText: "Phuc's iPhone",
                                      prefixIcon: Icon(Icons.smartphone),
                                    ),
                                  ),
                                ] else ...[
                                  TextFormField(
                                    key: const Key('pair_token_field'),
                                    controller: _tokenController,
                                    obscureText: _obscureToken,
                                    autocorrect: false,
                                    decoration: InputDecoration(
                                      labelText: 'HUB_TOKEN',
                                      hintText: '32-char hex token',
                                      prefixIcon: const Icon(Icons.vpn_key),
                                      suffixIcon: IconButton(
                                        onPressed: () => setState(
                                          () => _obscureToken = !_obscureToken,
                                        ),
                                        icon: Icon(
                                          _obscureToken
                                              ? Icons.visibility_outlined
                                              : Icons.visibility_off_outlined,
                                        ),
                                      ),
                                    ),
                                    validator: (value) {
                                      final v = value?.trim() ?? '';
                                      if (v.isEmpty) {
                                        return 'Enter your HUB_TOKEN';
                                      }
                                      return null;
                                    },
                                  ),
                                ],
                                if (store.error != null) ...[
                                  const SizedBox(height: 14),
                                  Container(
                                    padding: const EdgeInsets.all(12),
                                    decoration: BoxDecoration(
                                      color: scheme.errorContainer,
                                      borderRadius: BorderRadius.circular(10),
                                    ),
                                    child: Text(
                                      store.error!,
                                      style: TextStyle(
                                        color: scheme.onErrorContainer,
                                        fontSize: 13,
                                      ),
                                    ),
                                  ),
                                ],
                                const SizedBox(height: 18),
                                FilledButton.icon(
                                  key: const Key('pair_submit_button'),
                                  onPressed: store.loading ? null : _submit,
                                  icon: store.loading
                                      ? const SizedBox(
                                          width: 18,
                                          height: 18,
                                          child: CircularProgressIndicator(
                                            strokeWidth: 2,
                                          ),
                                        )
                                      : Icon(
                                          _method == _PairMethod.pairingCode
                                              ? Icons.link_rounded
                                              : Icons.login_rounded,
                                        ),
                                  label: Text(
                                    _method == _PairMethod.pairingCode
                                        ? 'Pair Device'
                                        : 'Connect with Token',
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        );
      },
    );
  }
}
