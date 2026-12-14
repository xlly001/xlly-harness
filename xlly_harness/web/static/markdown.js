(function () {
  function escapeHtml(s) {
    return s.replace(/[&<>"']/g, c => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;',
      '"': '&quot;', "'": '&#39;',
    }[c]));
  }
  function renderMarkdown(text) {
    if (!text) return '';
    let s = escapeHtml(text);
    const codeBlocks = [];
    s = s.replace(/```(?:\w+)?\n?([\s\S]*?)```/g, (m, code) => {
      const idx = codeBlocks.length;
      codeBlocks.push('<pre class="code-block"><code>'
        + code.replace(/\n$/, '') + '</code></pre>');
      return '\u0000CB' + idx + '\u0000';
    });
    s = s.replace(/`([^`\n]+)`/g, '<code class="inline">$1</code>');
    s = s.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>');
    s = s.replace(/\[([^\]]+)\]\(([^)]+)\)/g,
      '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
    s = s.replace(/^### (.+)$/gm, '<h3>$1</h3>');
    s = s.replace(/^## (.+)$/gm, '<h2>$1</h2>');
    s = s.replace(/^# (.+)$/gm, '<h1>$1</h1>');
    s = s.replace(/^- (.+)$/gm, '<li>$1</li>');
    s = s.replace(/(?:^<li>[\s\S]*?<\/li>\n?)+/gm, m => '<ul>' + m + '</ul>');
    const parts = s.split(/\n{2,}/);
    s = parts.map(p => {
      p = p.trim();
      if (!p) return '';
      if (/^<(pre|ul|h[123]|li)/.test(p)) return p;
      return '<p>' + p.replace(/\n/g, '<br>') + '</p>';
    }).join('');
    s = s.replace(/\u0000CB(\d+)\u0000/g, (m, i) => codeBlocks[+i]);
    return s;
  }
  window.renderMarkdown = renderMarkdown;
})();
