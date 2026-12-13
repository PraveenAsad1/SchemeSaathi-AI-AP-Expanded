
document.addEventListener("DOMContentLoaded", () => {

  // Mobile navigation
  const menuToggle = document.getElementById("menuToggle");
  const navLinks = document.getElementById("navLinks");

  menuToggle?.addEventListener("click", () => {
    navLinks?.classList.toggle("open");
  });

  navLinks?.querySelectorAll("a").forEach(a => {
    a.addEventListener("click", () => navLinks.classList.remove("open"));
  });

  // Open modals
  document.querySelectorAll("[data-open]").forEach(btn => {
    btn.addEventListener("click", () => {
      document.getElementById(btn.dataset.open)?.classList.add("show");
    });
  });

  // Close modals
  document.querySelectorAll("[data-close]").forEach(btn => {
    btn.addEventListener("click", () => {
      btn.closest(".modal-backdrop")?.classList.remove("show");
    });
  });

  document.querySelectorAll(".modal-backdrop").forEach(backdrop => {
    backdrop.addEventListener("click", e => {
      if (e.target === backdrop) {
        backdrop.classList.remove("show");
      }
    });
  });

  // Scheme category filters
  const cards = [...document.querySelectorAll(".scheme-card")];

  const filterCards = category => {
    let visible = 0;

    cards.forEach(card => {
      const show = category === "all" ||
                   card.dataset.category === category;

      card.hidden = !show;
      if (show) visible++;
    });

    const noResults = document.getElementById("noResults");
    if (noResults) noResults.hidden = visible > 0;
  };

  document.querySelectorAll(".filter").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".filter").forEach(b => {
        b.classList.remove("active");
      });

      btn.classList.add("active");
      filterCards(btn.dataset.filter);
    });
  });

  // Scheme details modal
  document.querySelectorAll(".learn-more").forEach(btn => {
    btn.addEventListener("click", () => {
      const title = document.getElementById("modalTitle");
      const info = document.getElementById("modalInfo");

      if (title) title.textContent = btn.dataset.title;
      if (info) info.textContent = btn.dataset.info;

      document.getElementById("infoModal")?.classList.add("show");
    });
  });

  // Search schemes
  document.getElementById("searchForm")?.addEventListener("submit", e => {
    e.preventDefault();

    const query = document.getElementById("schemeSearch")?.value.trim() || "";

    window.location.href = "/schemes" +
      (query ? "?q=" + encodeURIComponent(query) : "");
  });

  // AI Assistant demo
  document.getElementById("askForm")?.addEventListener("submit", e => {
    e.preventDefault();

    const q = document.getElementById("question")?.value.trim() || "";
    const answer = document.getElementById("answer");

    if (answer) {
      answer.textContent =
        `You asked: "${q}". Connect the policy retrieval backend for a grounded answer.`;
    }
  });

  // Eligibility demo
  document.getElementById("eligForm")?.addEventListener("submit", e => {
    e.preventDefault();

    const age = Number(document.getElementById("age")?.value);
    const state = document.getElementById("state")?.value;
    const occupation = document.getElementById("occupation")?.value;
    const incomeElement = document.getElementById("income");
    const income = incomeElement?.selectedOptions[0]?.text || "";

    const result = document.getElementById("eligResult");

    if (result) {
      result.textContent =
        `Details received: age ${age}, ${state}, ${occupation}, family income ${income}. This is a demo summary, not an official eligibility decision.`;
    }
  });

  // IMPORTANT:
  // No demo-auth handler here.
  // Login and Register forms must submit directly to Flask.

});
