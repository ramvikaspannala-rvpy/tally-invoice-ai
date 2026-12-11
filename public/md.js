/* Tiny, safe markdown renderer: escapes HTML first, then supports
   headings, bold, italics, code, links, lists and tables. */
(function (root) {
  function esc(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }
  var CHIPS = { "match": "match", "mismatch": "mismatch", "missing": "missing", "manual review": "review", "not applicable": "na" };

  function inline(s) {
    s = esc(s);
    s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
    s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    s = s.replace(/(^|[\s(])_([^_]+)_(?=[\s).,:;!?]|$)/g, "$1<em>$2</em>");
    s = s.replace(/(^|[\s(])\*([^*\s][^*]*)\*(?=[\s).,:;!?]|$)/g, "$1<em>$2</em>");
    s = s.replace(/\[([^\]]+)\]\((\/[^)\s]*|https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
    return s;
  }
  function cellHtml(c) {
    var t = c.trim(), key = t.toLowerCase();
    if (CHIPS[key]) return '<span class="chip ' + CHIPS[key] + '">' + esc(t) + "</span>";
    return inline(t);
  }
  function splitRow(line) {
    return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|");
  }
  function isSep(line) { return /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(line); }

  function render(text) {
    var lines = String(text || "").replace(/\r/g, "").split("\n"), out = [], i = 0;
    while (i < lines.length) {
      var line = lines[i];
      if (!line.trim()) { i++; continue; }
      if (/^\s*\|/.test(line) && i + 1 < lines.length && isSep(lines[i + 1])) {
        var head = splitRow(line), rows = [];
        i += 2;
        while (i < lines.length && /^\s*\|/.test(lines[i])) { rows.push(splitRow(lines[i])); i++; }
        var h = "<div class=\"tbl-wrap\"><table><thead><tr>" + head.map(function (c) { return "<th>" + inline(c.trim()) + "</th>"; }).join("") + "</tr></thead><tbody>";
        rows.forEach(function (r) { h += "<tr>" + r.map(function (c) { return "<td>" + cellHtml(c) + "</td>"; }).join("") + "</tr>"; });
        out.push(h + "</tbody></table></div>");
        continue;
      }
      var hm = line.match(/^(#{1,4})\s+(.*)$/);
      if (hm) { out.push("<h" + (hm[1].length + 1) + ">" + inline(hm[2]) + "</h" + (hm[1].length + 1) + ">"); i++; continue; }
      if (/^\s*[-*]\s+/.test(line)) {
        var items = [];
        while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) { items.push(lines[i].replace(/^\s*[-*]\s+/, "")); i++; }
        out.push("<ul>" + items.map(function (x) { return "<li>" + inline(x) + "</li>"; }).join("") + "</ul>");
        continue;
      }
      if (/^\s*\d+\.\s+/.test(line)) {
        var nums = [];
        while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) { nums.push(lines[i].replace(/^\s*\d+\.\s+/, "")); i++; }
        out.push("<ol>" + nums.map(function (x) { return "<li>" + inline(x) + "</li>"; }).join("") + "</ol>");
        continue;
      }
      var para = [];
      while (i < lines.length && lines[i].trim() && !/^\s*\|/.test(lines[i]) && !/^\s*[-*]\s+/.test(lines[i]) && !/^#{1,4}\s/.test(lines[i]) && !/^\s*\d+\.\s+/.test(lines[i])) { para.push(lines[i]); i++; }
      out.push("<p>" + para.map(inline).join("<br>") + "</p>");
    }
    return out.join("");
  }
  root.renderMarkdown = render;
  if (typeof module !== "undefined") module.exports = { render: render };
})(typeof window !== "undefined" ? window : globalThis);
