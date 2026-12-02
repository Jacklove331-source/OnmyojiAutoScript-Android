import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:oasx/ui/api.dart';
import 'package:oasx/ui/pages/diag_card.dart';
import 'package:oasx/ui/theme.dart';

class _DiagMockAdapter implements HttpClientAdapter {
  _DiagMockAdapter({
    this.configured = true,
    this.mode = 'relay',
    this.autoUpload = true,
    this.lastUpload,
  });

  bool configured;
  String mode;
  bool autoUpload;
  String repo = '';
  Map<String, dynamic>? lastUpload;
  int uploadCalls = 0;
  Map<String, dynamic>? lastConfigPatch;
  Map<String, dynamic>? lastUploadBody;

  Map<String, dynamic> _statusPayload() => <String, dynamic>{
        'ok': true,
        'mode': configured ? mode : 'unconfigured',
        'configured': configured,
        'bundled': false,
        'enabled': configured,
        'auto_upload': configured && autoUpload,
        'repo': configured && mode == 'gitcode' ? repo : '',
        'branch': configured && mode == 'gitcode' ? 'main' : '',
        'relay_host': configured && mode == 'relay' ? 'diag.oasx-relay.workers.dev' : '',
        'label': '云端诊断回传',
        'uploading': false,
        'last_error': '',
        'last_upload': lastUpload,
        'history': lastUpload == null ? <Object>[] : <Object>[lastUpload!],
      };

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    final String path = options.uri.path;
    if (path == '/diag/status') {
      return ResponseBody.fromString(jsonEncode(_statusPayload()), 200);
    }
    if (path == '/diag/config') {
      final Object? raw = options.data;
      final Map<String, dynamic> patch = raw is Map
          ? Map<String, dynamic>.from(raw)
          : (raw is String && raw.isNotEmpty
              ? Map<String, dynamic>.from(jsonDecode(raw) as Map)
              : <String, dynamic>{});
      lastConfigPatch = patch;
      if (patch.containsKey('repo') && '${patch['repo']}'.contains('/')) {
        repo = '${patch['repo']}';
        mode = 'gitcode';
        configured = true;
      }
      if (patch.containsKey('auto_upload')) {
        autoUpload = patch['auto_upload'] == true;
      }
      return ResponseBody.fromString(jsonEncode(_statusPayload()), 200);
    }
    if (path == '/diag/upload') {
      uploadCalls++;
      final Object? raw = options.data;
      lastUploadBody = raw is Map
          ? Map<String, dynamic>.from(raw)
          : (raw is String && raw.isNotEmpty
              ? Map<String, dynamic>.from(jsonDecode(raw) as Map)
              : <String, dynamic>{});
      lastUpload = <String, dynamic>{
        'ok': true,
        'mode': mode,
        'path': 'reports/20261202/192500_001_manual_KekkaiUtilize_u8a1f.zip',
        'size_bytes': 151552,
        'has_screenshot': lastUploadBody?['include_screenshot'] != false,
        'trigger': 'manual',
        'task': 'KekkaiUtilize',
        'note': lastUploadBody?['note'] ?? '',
        'uploaded_at': '2026-12-02 19:25:00 +0800',
      };
      return ResponseBody.fromString(jsonEncode(lastUpload), 200);
    }
    return ResponseBody.fromString(jsonEncode(<String, Object>{'ok': true}), 200);
  }

  @override
  void close({bool force = false}) {}
}

OasApi _buildApi(_DiagMockAdapter adapter) {
  final Dio dio = Dio(BaseOptions(
    baseUrl: 'http://127.0.0.1:22267',
    responseType: ResponseType.plain,
  ));
  dio.httpClientAdapter = adapter;
  return OasApi.withClient(dio);
}

Future<void> _loadPreviewFonts() async {
  final File reg = File(r'C:\Windows\Fonts\Deng.ttf');
  final File bold = File(r'C:\Windows\Fonts\Dengb.ttf');
  if (reg.existsSync()) {
    final FontLoader loader = FontLoader('DengPreview');
    loader.addFont(Future<ByteData>.value(
        ByteData.sublistView(reg.readAsBytesSync())));
    if (bold.existsSync()) {
      loader.addFont(Future<ByteData>.value(
          ByteData.sublistView(bold.readAsBytesSync())));
    }
    await loader.load();
  }
  final File icons = File(
      r'D:\3D\YYS2\_tools\flutter\bin\cache\artifacts\material_fonts\materialicons-regular.otf');
  if (icons.existsSync()) {
    final FontLoader iconLoader = FontLoader('MaterialIcons');
    iconLoader.addFont(Future<ByteData>.value(
        ByteData.sublistView(icons.readAsBytesSync())));
    await iconLoader.load();
  }
}

Widget _phoneFrame({
  required String caption,
  required String subcaption,
  required Widget child,
  required OasPalette p,
}) {
  return SizedBox(
    width: 360,
    child: Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        Padding(
          padding: const EdgeInsets.only(bottom: 8),
          child: Row(
            children: <Widget>[
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                decoration: BoxDecoration(
                  color: p.vermilion.withOpacity(0.12),
                  borderRadius: BorderRadius.circular(999),
                ),
                child: Text(
                  caption,
                  style: TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                    color: p.vermilion,
                  ),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  subcaption,
                  style: TextStyle(fontSize: 11.5, color: p.inkSoft),
                  overflow: TextOverflow.ellipsis,
                ),
              ),
            ],
          ),
        ),
        Container(
          padding: const EdgeInsets.fromLTRB(14, 14, 14, 16),
          decoration: BoxDecoration(
            color: p.bg,
            borderRadius: BorderRadius.circular(20),
            border: Border.all(color: p.line, width: 1.5),
            boxShadow: <BoxShadow>[
              BoxShadow(
                color: Colors.black.withOpacity(0.10),
                blurRadius: 18,
                offset: const Offset(0, 8),
              ),
            ],
          ),
          child: child,
        ),
      ],
    ),
  );
}

void main() {
  testWidgets('public relay mode renders compact and full cards and uploads manually',
      (WidgetTester tester) async {
    final _DiagMockAdapter adapter = _DiagMockAdapter(
      configured: true,
      mode: 'relay',
      autoUpload: true,
      lastUpload: <String, dynamic>{
        'uploaded_at': '2026-12-02 19:20:00 +0800',
        'trigger': 'task_failed',
        'size_bytes': 142336,
        'has_screenshot': true,
      },
    );
    final OasApi api = _buildApi(adapter);

    await tester.pumpWidget(MaterialApp(
      theme: buildOasTheme(Brightness.light),
      home: Scaffold(
        body: ListView(
          padding: const EdgeInsets.all(16),
          children: <Widget>[
            OasDiagCard(api: api, compact: true),
            OasDiagCard(api: api, compact: false),
          ],
        ),
      ),
    ));
    await tester.pumpAndSettle();

    expect(find.text('云端诊断回传'), findsNWidgets(2));
    expect(find.text('2-3天随机时间修复'), findsNWidgets(2));
    expect(find.text('匿名脱敏上传 · 不含密钥与密码'), findsOneWidget);
    expect(find.text('任务报错 / 调度异常自动上报'), findsOneWidget);
    expect(find.text('一键上报当前现场'), findsOneWidget);

    await tester.tap(find.text('上报现场'));
    await tester.pumpAndSettle();
    expect(find.text('上报当前现场'), findsOneWidget);
    expect(find.text('附带当前后台虚拟屏截图'), findsOneWidget);

    await tester.tap(find.text('立即上传'));
    await tester.pumpAndSettle();
    expect(adapter.uploadCalls, 1);
    expect(tester.takeException(), isNull);
  });

  testWidgets('unconfigured public build allows configuring private channel in Me page',
      (WidgetTester tester) async {
    final _DiagMockAdapter adapter = _DiagMockAdapter(
      configured: false,
      mode: 'unconfigured',
      autoUpload: false,
    );
    final OasApi api = _buildApi(adapter);

    await tester.pumpWidget(MaterialApp(
      theme: buildOasTheme(Brightness.dark),
      home: Scaffold(
        body: ListView(
          padding: const EdgeInsets.all(16),
          children: <Widget>[
            OasDiagCard(api: api, compact: true),
            OasDiagCard(api: api, compact: false),
          ],
        ),
      ),
    ));
    await tester.pumpAndSettle();

    // 庭院精简卡隐藏，仅我的页展示配置入口
    expect(find.text('配置'), findsOneWidget);
    expect(find.text('一键上报当前现场'), findsNothing);

    await tester.tap(find.text('配置'));
    await tester.pumpAndSettle();
    expect(find.text('配置私有诊断通道'), findsOneWidget);

    final Finder fields = find.byType(TextField);
    await tester.enterText(fields.at(0), 'wrsndm1/oas-diag-private');
    await tester.enterText(fields.at(1), 'FAKE_TEST_TOKEN');
    await tester.tap(find.text('保存并启用'));
    await tester.pumpAndSettle();

    expect(adapter.configured, isTrue);
    expect(adapter.repo, 'wrsndm1/oas-diag-private');
    expect(find.text('一键上报当前现场'), findsOneWidget);
    expect(find.text('2-3天随机时间修复'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('render public diag card preview image when requested',
      (WidgetTester tester) async {
    final String outPath =
        Platform.environment['RENDER_DIAG_PREVIEW_OUT'] ?? '';
    if (outPath.isEmpty) return;

    await tester.runAsync(_loadPreviewFonts);

    final _DiagMockAdapter adapter = _DiagMockAdapter(
      configured: true,
      mode: 'relay',
      autoUpload: true,
      lastUpload: <String, dynamic>{
        'uploaded_at': '2026-12-02 19:20:00 +0800',
        'trigger': 'task_failed',
        'size_bytes': 148480,
        'has_screenshot': true,
      },
    );
    final OasApi api = _buildApi(adapter);
    final ThemeData baseTheme = buildOasTheme(Brightness.dark);
    final ThemeData theme = baseTheme.copyWith(
      textTheme: baseTheme.textTheme.apply(fontFamily: 'DengPreview'),
    );

    final GlobalKey boundaryKey = GlobalKey();
    tester.view.physicalSize = const Size(1220, 620);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    final OasPalette p = OasPalette.dark;
    const Color canvasBg = Color(0xFF100A1A);
    await tester.pumpWidget(MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: theme,
      home: Scaffold(
        backgroundColor: canvasBg,
        body: Center(
          child: RepaintBoundary(
            key: boundaryKey,
            child: Container(
              width: 1180,
              color: canvasBg,
              padding: const EdgeInsets.fromLTRB(24, 22, 24, 24),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Row(
                    children: <Widget>[
                      Text(
                        'OASX Mobile 公开版 · 云端诊断回传成品效果（无密钥中转模式）',
                        style: TextStyle(
                          fontFamily: 'DengPreview',
                          fontSize: 18,
                          fontWeight: FontWeight.w700,
                          color: p.ink,
                        ),
                      ),
                      const Spacer(),
                      Container(
                        padding: const EdgeInsets.symmetric(
                            horizontal: 10, vertical: 4),
                        decoration: BoxDecoration(
                          color: p.jade.withOpacity(0.14),
                          borderRadius: BorderRadius.circular(999),
                        ),
                        child: Text(
                          '零 Token · 自动脱敏 · 中转直写私有库',
                          style: TextStyle(
                            fontFamily: 'DengPreview',
                            fontSize: 11.5,
                            fontWeight: FontWeight.w700,
                            color: p.jade,
                          ),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 18),
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      _phoneFrame(
                        caption: '① 庭院首页',
                        subcaption: '精简卡片 · 一键手动上报',
                        p: p,
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: <Widget>[
                            Text(
                              '庭院快捷入口',
                              style: TextStyle(
                                fontSize: 12,
                                fontWeight: FontWeight.w700,
                                color: p.inkSoft,
                              ),
                            ),
                            OasDiagCard(api: api, compact: true),
                            const SizedBox(height: 12),
                            Text(
                              '默认开启异常自动回传，不占用前台画面；遇到问题也可直接点右侧「上报现场」。',
                              style: TextStyle(
                                fontSize: 11,
                                color: p.inkDim,
                                height: 1.45,
                              ),
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(width: 24),
                      _phoneFrame(
                        caption: '② 「我的」页',
                        subcaption: '完整控制卡 · 开关自动上报',
                        p: p,
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: <Widget>[
                            Text(
                              '诊断与反馈管理',
                              style: TextStyle(
                                fontSize: 12,
                                fontWeight: FontWeight.w700,
                                color: p.inkSoft,
                              ),
                            ),
                            OasDiagCard(api: api, compact: false),
                          ],
                        ),
                      ),
                      const SizedBox(width: 24),
                      _phoneFrame(
                        caption: '③ 手动上报弹窗',
                        subcaption: '可写备注 + 附带后台游戏截图',
                        p: p,
                        child: Material(
                          color: p.surface,
                          borderRadius: BorderRadius.circular(16),
                          child: Container(
                            padding: const EdgeInsets.fromLTRB(16, 16, 16, 12),
                            decoration: BoxDecoration(
                              color: p.surface,
                              borderRadius: BorderRadius.circular(16),
                              border: Border.all(color: p.line),
                            ),
                            child: Column(
                              mainAxisSize: MainAxisSize.min,
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: <Widget>[
                                Text(
                                  '上报当前现场',
                                  style: TextStyle(
                                    fontSize: 16,
                                    fontWeight: FontWeight.w700,
                                    color: p.ink,
                                  ),
                                ),
                                const SizedBox(height: 10),
                                Text(
                                  '将打包运行日志、脱敏配置、调度状态与后台游戏截图上传至诊断服务，方便定位与修复问题（自动隐藏所有密钥和隐私字段）。',
                                  style: TextStyle(
                                    fontSize: 12,
                                    color: p.inkDim,
                                    height: 1.4,
                                  ),
                                ),
                                const SizedBox(height: 10),
                                Container(
                                  width: double.infinity,
                                  padding: const EdgeInsets.all(10),
                                  decoration: BoxDecoration(
                                    borderRadius: BorderRadius.circular(6),
                                    border: Border.all(color: p.line),
                                  ),
                                  child: Text(
                                    '可选备注（如：等任务没关游戏 / 探索卡住）',
                                    style: TextStyle(
                                      fontSize: 12,
                                      color: p.inkDim,
                                    ),
                                  ),
                                ),
                                const SizedBox(height: 10),
                                Row(
                                  children: <Widget>[
                                    Icon(Icons.check_box,
                                        size: 20, color: p.vermilion),
                                    const SizedBox(width: 8),
                                    Text(
                                      '附带当前后台虚拟屏截图',
                                      style: TextStyle(
                                        fontSize: 12.5,
                                        color: p.ink,
                                      ),
                                    ),
                                  ],
                                ),
                                const SizedBox(height: 12),
                                Row(
                                  mainAxisAlignment: MainAxisAlignment.end,
                                  children: <Widget>[
                                    TextButton(
                                      onPressed: () {},
                                      child: const Text('取消'),
                                    ),
                                    const SizedBox(width: 8),
                                    FilledButton(
                                      onPressed: () {},
                                      child: const Text('立即上传'),
                                    ),
                                  ],
                                ),
                              ],
                            ),
                          ),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    ));
    await tester.pumpAndSettle();

    await tester.runAsync(() async {
      final RenderRepaintBoundary boundary = boundaryKey.currentContext!
          .findRenderObject()! as RenderRepaintBoundary;
      final ui.Image image = await boundary.toImage(pixelRatio: 2.0);
      final ByteData? byteData =
          await image.toByteData(format: ui.ImageByteFormat.png);
      final File outFile = File(outPath);
      outFile.parent.createSync(recursive: true);
      outFile.writeAsBytesSync(byteData!.buffer.asUint8List());
    });
  });
}
