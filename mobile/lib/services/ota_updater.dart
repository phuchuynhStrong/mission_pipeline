import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

class InstalledAppVersion {
  const InstalledAppVersion({
    required this.versionName,
    required this.buildNumber,
  });

  final String versionName;
  final int buildNumber;
}

enum OtaInstallOutcome {
  installing,
  permissionRequired,
  unsupported,
}

/// Platform interface for checking installed Android version and triggering
/// self-hosted APK download + native package installer.
abstract class OtaUpdater {
  Future<InstalledAppVersion?> getInstalledVersion();

  Future<OtaInstallOutcome> downloadAndInstall({
    required String url,
    required String token,
    String? sha256,
    ValueChanged<int>? onProgress,
  });
}

class MethodChannelOtaUpdater implements OtaUpdater {
  static const MethodChannel _channel = MethodChannel(
    'com.missionpipeline.fleet_mobile/ota',
  );

  bool get _isAndroid =>
      !kIsWeb && defaultTargetPlatform == TargetPlatform.android;

  @override
  Future<InstalledAppVersion?> getInstalledVersion() async {
    if (!_isAndroid) return null;
    try {
      final raw = await _channel.invokeMapMethod<String, dynamic>(
        'getAppVersion',
      );
      if (raw == null) return null;
      final versionName = (raw['versionName'] ?? '0.0.0').toString();
      final buildRaw = raw['buildNumber'];
      final buildNumber = buildRaw is int
          ? buildRaw
          : int.tryParse(buildRaw?.toString() ?? '') ?? 0;
      if (buildNumber <= 0) return null;
      return InstalledAppVersion(
        versionName: versionName,
        buildNumber: buildNumber,
      );
    } on MissingPluginException {
      return null;
    } on PlatformException {
      return null;
    }
  }

  @override
  Future<OtaInstallOutcome> downloadAndInstall({
    required String url,
    required String token,
    String? sha256,
    ValueChanged<int>? onProgress,
  }) async {
    if (!_isAndroid) return OtaInstallOutcome.unsupported;
    _channel.setMethodCallHandler((call) async {
      if (call.method == 'onProgress' && onProgress != null) {
        final pct = call.arguments;
        if (pct is int) onProgress(pct.clamp(0, 100));
      }
    });
    try {
      final result = await _channel.invokeMethod<String>(
        'downloadAndInstall',
        <String, dynamic>{
          'url': url,
          'token': token,
          if (sha256 != null && sha256.isNotEmpty) 'sha256': sha256,
        },
      );
      if (result == 'permission_required') {
        return OtaInstallOutcome.permissionRequired;
      }
      return OtaInstallOutcome.installing;
    } on MissingPluginException {
      return OtaInstallOutcome.unsupported;
    } finally {
      _channel.setMethodCallHandler(null);
    }
  }
}
