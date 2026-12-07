// 轻量增强：分享链接复制、小传编辑器动态段落行。
// 核心流程（已读登记/撤销、表单保存）全部使用原生表单 POST，禁用 JS 也可用。
(function () {
  "use strict";

  // ---------- 复制分享链接 ----------
  document.addEventListener("click", async function (event) {
    var btn = event.target.closest("[data-copy-url]");
    if (!btn) return;
    var input = document.querySelector(btn.getAttribute("data-copy-target"));
    var url = input ? input.value : btn.getAttribute("data-copy-url");
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(url);
      } else {
        input && input.select();
        document.execCommand("copy");
      }
      var old = btn.textContent;
      btn.textContent = "已复制 ✓";
      setTimeout(function () { btn.textContent = old; }, 1600);
    } catch (err) {
      if (input) { input.select(); }
    }
  });

  // ---------- 小传编辑器：动态增删段落 ----------
  var editor = document.getElementById("bio-rows");
  var addBtn = document.getElementById("add-paragraph");
  if (editor && addBtn) {
    var plotOptions = window.BIO_PLOTS || [];

    function plotCheckboxes(checkedIds) {
      var html = '<div class="checkbox-grid req-checks">';
      plotOptions.forEach(function (p) {
        var checked = checkedIds && checkedIds.indexOf(p.id) !== -1 ? "checked" : "";
        html +=
          '<label class="checkbox-item"><input type="checkbox" name="reqs_IDX" value="' + p.id + '" ' +
          checked + '><span>' + escapeHtml(p.label) +
          ' <span class="plot-key">(' + escapeHtml(p.key) + ')</span></span></label>';
      });
      html += "</div>";
      return html;
    }

    function renumber() {
      var rows = editor.querySelectorAll(".para-editor-row");
      rows.forEach(function (row, i) {
        row.querySelector(".para-index-label").textContent = "第 " + (i + 1) + " 段";
        row.querySelectorAll('input[type="checkbox"][name^="reqs_"]').forEach(function (cb) {
          cb.setAttribute("name", "reqs_" + i);
        });
      });
    }

    function addRow(body, reqIds) {
      var row = document.createElement("div");
      row.className = "para-editor-row";
      row.innerHTML =
        '<div class="para-row-head">' +
        '<strong class="para-index-label">新段落</strong>' +
        '<button type="button" class="btn btn-danger-ghost btn-sm remove-row">删除本段</button>' +
        "</div>" +
        '<textarea name="bodies" rows="4" placeholder="输入小传正文……"></textarea>' +
        '<div class="req-box"><details open><summary>所需前情（该段披露前必须已读的情节，可多选）</summary>' +
        plotCheckboxes(reqIds || []) + "</details></div>";
      editor.appendChild(row);
      if (body) { row.querySelector("textarea").value = body; }
      renumber();
    }

    addBtn.addEventListener("click", function () { addRow("", []); });

    editor.addEventListener("click", function (event) {
      var del = event.target.closest(".remove-row");
      if (!del) return;
      del.closest(".para-editor-row").remove();
      renumber();
    });

    // 初始行已经由服务端渲染好 name=reqs_i，这里只确保编号连续
    renumber();
  }

  function escapeHtml(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
})();
