import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../utils/bangla_format.dart';

class StudyContextSection extends StatelessWidget {
  final List<Map<String, dynamic>> timeline;
  final Map<String, dynamic>? knowledgeMap;

  const StudyContextSection({
    super.key,
    required this.timeline,
    required this.knowledgeMap,
  });

  Uri? _source(Object? raw) {
    final uri = raw is String ? Uri.tryParse(raw) : null;
    return uri != null && uri.scheme == 'https' && uri.host.isNotEmpty
        ? uri
        : null;
  }

  Widget _sourceLink(Uri source, Object? name) => TextButton(
        onPressed: () => launchUrl(source),
        child: Text(name is String && name.isNotEmpty ? name : 'সূত্র'),
      );

  @override
  Widget build(BuildContext context) {
    final events = <Widget>[];
    for (final event in timeline) {
      final date = event['date'];
      final title = event['title_bn'];
      final why = event['why_bn'];
      final source = _source(event['source_url']);
      if (date is! String || DateTime.tryParse(date) == null ||
          title is! String || title.trim().isEmpty ||
          why is! String || why.trim().isEmpty || source == null) {
        continue;
      }
      events.add(ListTile(
        contentPadding: EdgeInsets.zero,
        title: Text(title),
        subtitle: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(toBanglaDigits(date)),
            Text(why),
            _sourceLink(source, event['source_name']),
          ],
        ),
      ));
    }

    final labels = <String, String>{};
    final rawNodes = knowledgeMap?['nodes'];
    if (rawNodes is List) {
      for (final node in rawNodes.whereType<Map>()) {
        final id = node['id'];
        final label = node['label_bn'];
        if (id is String && label is String && _source(node['source_url']) != null) {
          labels[id] = label;
        }
      }
    }
    final connections = <Widget>[];
    final rawEdges = knowledgeMap?['edges'];
    if (rawEdges is List) {
      for (final edge in rawEdges.whereType<Map>()) {
        final from = labels[edge['from']];
        final to = labels[edge['to']];
        final reason = edge['label_bn'];
        final source = _source(edge['source_url']);
        if (from == null || to == null || reason is! String ||
            reason.trim().isEmpty || source == null) {
          continue;
        }
        connections.add(ListTile(
          contentPadding: EdgeInsets.zero,
          title: Text('$from → $to'),
          subtitle: Text(reason),
          trailing: _sourceLink(source, 'সূত্র'),
        ));
      }
    }
    return Material(
      type: MaterialType.transparency,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (events.length > 1)
            ExpansionTile(
              tilePadding: EdgeInsets.zero,
              title: const Text('ঘটনাক্রম ও পটভূমি'),
              children: events,
            ),
          if (connections.isNotEmpty)
            ExpansionTile(
              tilePadding: EdgeInsets.zero,
              title: const Text('জ্ঞানচিত্র'),
              children: connections,
            ),
        ],
      ),
    );
  }
}
