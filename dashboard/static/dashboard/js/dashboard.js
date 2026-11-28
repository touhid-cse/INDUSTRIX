
document.addEventListener("DOMContentLoaded", function () {

    // =========================================
    // AGENT TABLE SEARCH
    // =========================================

    const searchInput = document.getElementById("agentSearch");

    if (searchInput) {
        searchInput.addEventListener("input", function () {
            const searchValue = this.value.toLowerCase();

            document.querySelectorAll(".agent-row").forEach(function (row) {
                row.style.display = row.innerText.toLowerCase().includes(searchValue)
                    ? ""
                    : "none";
            });
            refreshBulkSelection();
        });
    }

    const selectAllAgents = document.getElementById("selectAllAgents");
    const agentCheckboxes = Array.from(document.querySelectorAll(".agent-select"));
    const selectedAgentCount = document.getElementById("selectedAgentCount");
    const bulkAction = document.getElementById("bulkAgentAction");
    const bulkOU = document.getElementById("bulkAgentOU");

    function refreshBulkSelection() {
        const visible = agentCheckboxes.filter((checkbox) =>
            checkbox.closest("tr").style.display !== "none"
        );
        const selected = agentCheckboxes.filter((checkbox) => checkbox.checked);
        if (selectedAgentCount) selectedAgentCount.textContent = `${selected.length} selected`;
        if (selectAllAgents) {
            selectAllAgents.checked = visible.length > 0 && visible.every((checkbox) => checkbox.checked);
            selectAllAgents.indeterminate = visible.some((checkbox) => checkbox.checked) && !selectAllAgents.checked;
        }
    }

    if (selectAllAgents) {
        selectAllAgents.addEventListener("change", function () {
            agentCheckboxes.forEach((checkbox) => {
                if (checkbox.closest("tr").style.display !== "none") checkbox.checked = this.checked;
            });
            refreshBulkSelection();
        });
    }
    agentCheckboxes.forEach((checkbox) => checkbox.addEventListener("change", refreshBulkSelection));
    if (bulkAction && bulkOU) {
        const updateBulkOU = () => {
            const needsOU = bulkAction.value === "assign";
            bulkOU.disabled = !needsOU;
            bulkOU.required = needsOU;
        };
        bulkAction.addEventListener("change", updateBulkOU);
        updateBulkOU();
    }
    refreshBulkSelection();

    const bulkAgentForm = document.getElementById("bulkAgentForm");
    if (bulkAgentForm) {
        bulkAgentForm.addEventListener("submit", function (event) {
            if (!agentCheckboxes.some((checkbox) => checkbox.checked)) {
                event.preventDefault();
                alert("Select at least one Agent.");
            } else if (!bulkAction.value) {
                event.preventDefault();
                alert("Choose an action.");
            } else {
                let message = "";
                if (bulkAction.value === "assign") {
                    message = "Move the selected Agents to the chosen OU? Their monitoring and inventory data will be kept.";
                } else if (bulkAction.value === "unassign") {
                    message = "Remove the selected Agents from their OU? Their monitoring and inventory data will be kept.";
                } else if (bulkAction.value === "delete") {
                    message = "Permanently delete the selected Agents and all their monitoring and inventory records? This cannot be undone.";
                }
                if (message && !confirm(message)) event.preventDefault();
            }
        });
    }

    // =========================================
    // TREE EXPAND / COLLAPSE
    // =========================================

    document.querySelectorAll("[data-tree-toggle]").forEach(function (button) {
        button.addEventListener("click", function () {
            const node = this.closest(".hierarchy-node");
            if (!node) return;

            node.classList.toggle("collapsed");
            this.textContent = node.classList.contains("collapsed") ? "▸" : "▾";
        });
    });

    // =========================================
    // THREE-DOT ACTION MENUS
    // =========================================

    document.querySelectorAll("[data-menu-toggle]").forEach(function (button) {
        button.addEventListener("click", function (event) {
            event.stopPropagation();

            const row = this.closest(".hierarchy-row");
            const menu = row ? row.querySelector(".hierarchy-menu") : null;

            closeHierarchyMenus();

            if (menu) {
                menu.classList.add("show");
            }
        });
    });

    // =========================================
    // RIGHT-CLICK ACTION MENUS
    // =========================================

    document.addEventListener("contextmenu", function (event) {
        const row = event.target.closest(".hierarchy-row");

        if (!row || !row.querySelector(".hierarchy-menu")) return;

        event.preventDefault();
        closeHierarchyMenus();

        const menu = row.querySelector(".hierarchy-menu");
        menu.classList.add("show");
        menu.style.position = "fixed";

        const menuWidth = 230;
        const menuHeight = menu.offsetHeight || 180;

        let x = event.clientX;
        let y = event.clientY;

        if (x + menuWidth > window.innerWidth) {
            x = window.innerWidth - menuWidth - 8;
        }

        if (y + menuHeight > window.innerHeight) {
            y = window.innerHeight - menuHeight - 8;
        }

        menu.style.left = x + "px";
        menu.style.top = y + "px";
    });

    // =========================================
    // CLOSE MENUS
    // =========================================

    document.addEventListener("click", function (event) {
        if (
            !event.target.closest(".hierarchy-menu") &&
            !event.target.closest("[data-menu-toggle]")
        ) {
            closeHierarchyMenus();
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape") {
            closeHierarchyMenus();
        }
    });

    // =========================================
    // HIERARCHY ACTIONS
    // =========================================

    document.querySelectorAll(".hierarchy-menu [data-action]").forEach(function (button) {
        button.addEventListener("click", function () {
            const action = this.dataset.action;
            const url = this.dataset.url;
            const name = this.dataset.name || "";
            const parentId = this.dataset.parentId;

            closeHierarchyMenus();

            if (action === "create-domain") {
                const newName = prompt("Enter Domain name:");

                if (!newName || !newName.trim()) return;

                submitPostForm(url, {
                    organization: parentId,
                    name: newName.trim()
                });
            }

            else if (action === "create-ou") {
                const newName = prompt("Enter Organizational Unit name:");

                if (!newName || !newName.trim()) return;

                submitPostForm(url, {
                    domain: parentId,
                    name: newName.trim()
                });
            }

            else if (action === "rename") {
                const newName = prompt("Enter new name:", name);

                if (!newName || !newName.trim()) return;

                submitPostForm(url, {
                    name: newName.trim()
                });
            }

            else if (action === "settings") {
                const description = prompt(
                    "Enter description:",
                    this.dataset.description || ""
                );

                if (description === null) return;

                const active = confirm(
                    "Keep '" + name + "' active?\n\nOK = Active\nCancel = Inactive"
                );

                submitPostForm(url, {
                    description: description,
                    is_active: active ? "1" : "0"
                });
            }

            else if (action === "delete") {
                const confirmed = confirm(
                    "Are you sure you want to delete '" + name + "'?\n\n" +
                    "Deletion will be blocked if it contains child items or assigned agents."
                );

                if (!confirmed) return;

                submitPostForm(url, {});
            }
        });
    });

    // =========================================
    // CONFIRM REMOVE AGENT
    // =========================================

    document.querySelectorAll("form[data-confirm]").forEach(function (form) {
        form.addEventListener("submit", function (event) {
            if (!confirm(this.dataset.confirm)) {
                event.preventDefault();
            }
        });
    });

});


function closeHierarchyMenus() {
    document.querySelectorAll(".hierarchy-menu.show").forEach(function (menu) {
        menu.classList.remove("show");
        menu.style.left = "";
        menu.style.top = "";
        menu.style.position = "";
    });
}


// =========================================
// CREATE POST FORM WITH CSRF
// =========================================

function submitPostForm(url, fields) {

    const form = document.createElement("form");
    form.method = "POST";
    form.action = url;

    const csrfInput = document.querySelector(
        'input[name="csrfmiddlewaretoken"]'
    );

    if (!csrfInput) {
        alert("CSRF token not found. Refresh the page and try again.");
        return;
    }

    const csrf = document.createElement("input");
    csrf.type = "hidden";
    csrf.name = "csrfmiddlewaretoken";
    csrf.value = csrfInput.value;

    form.appendChild(csrf);

    Object.entries(fields).forEach(function ([key, value]) {
        const input = document.createElement("input");
        input.type = "hidden";
        input.name = key;
        input.value = value;
        form.appendChild(input);
    });

    document.body.appendChild(form);
    form.submit();
}
