import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:oasx/ui/api.dart';
import 'package:oasx/ui/config_picker.dart';
import 'package:oasx/ui/theme.dart';

class _ImportAdapter implements HttpClientAdapter {
  RequestOptions? request;
  List<int> bytes = <int>[];

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    request = options;
    bytes = await requestStream!.expand((Uint8List chunk) => chunk).toList();
    return ResponseBody.fromString(
      jsonEncode(<String, Object>{
        'ok': true,
        'config_name': '大号_import',
        'enabled_tasks': <String>['KekkaiUtilize'],
        'configs': <String>['oas1', '大号', '大号_import'],
        'renamed': true,
      }),
      200,
    );
  }

  @override
  void close({bool force = false}) {}
}

void main() {
  testWidgets('导入保留原始字节并刷新配置列表，用户可暂不切换', (WidgetTester tester) async {
    const MethodChannel channel = MethodChannel('oasx/system');
    final Uint8List bytes = Uint8List.fromList(
      <int>[0xef, 0xbb, 0xbf, ...utf8.encode('{"config_name":"大号"}')],
    );
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(channel, (MethodCall call) async {
      expect(call.method, 'pickConfig');
      return <String, Object>{'file_name': '大号.json', 'bytes': bytes};
    });
    addTearDown(() => messenger.setMockMethodCallHandler(channel, null));

    final adapter = _ImportAdapter();
    final dio = Dio(BaseOptions(baseUrl: 'http://127.0.0.1:22267'))
      ..httpClientAdapter = adapter;
    final api = OasApi.withClient(dio);
    await tester.pumpWidget(MaterialApp(
      theme: buildOasTheme(Brightness.light),
      home: Scaffold(
        body: OasConfigPicker(names: const <String>['oas1', '大号'], api: api),
      ),
    ));

    await tester.tap(find.text('导入 JSON 配置（最大 4 MiB）'));
    // 确认弹窗关闭前，底层按钮的进度指示器会持续播放。
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(adapter.request?.method, 'POST');
    expect(adapter.request?.path, '/config/import');
    expect(adapter.request?.uri.queryParameters['file_name'], '大号.json');
    expect(adapter.request?.headers[Headers.contentLengthHeader], bytes.length);
    expect(adapter.bytes, bytes);
    expect(find.text('配置名称：大号_import'), findsOneWidget);
    expect(find.text('结界蹭卡'), findsOneWidget);
    expect(find.text('存在同名配置，已自动使用新名称保存。'), findsOneWidget);

    await tester.tap(find.text('暂不切换'));
    await tester.pumpAndSettle();

    expect(find.text('配置导入成功'), findsNothing);
    expect(find.text('大号_import'), findsOneWidget);
    expect(find.text('大号'), findsOneWidget);
    expect(find.text('oas1（当前）'), findsOneWidget);
    expect(api.activeConfig, 'oas1');
  });
}
