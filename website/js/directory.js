"use strict";
const query = document.querySelector("#search");
const facets = [...document.querySelectorAll("[data-facet]")];
const cards = [...document.querySelectorAll("[data-search]")];
const update = () => {
  const tokens = query.value.toLocaleLowerCase().trim().split(/\s+/).filter(Boolean);
  let count = 0;
  for (const card of cards) {
    const visible = tokens.every(token => card.dataset.search.toLocaleLowerCase().includes(token))
      && facets.every(facet => !facet.value || JSON.parse(card.dataset[facet.dataset.facet]).includes(facet.value));
    card.hidden = !visible;
    if (visible) count++;
  }
  document.querySelector("#count").textContent = count + (count === 1 ? " profile" : " profiles");
  document.querySelector("#empty").hidden = count !== 0;
};
query.addEventListener("input", update);
for (const facet of facets) facet.addEventListener("change", update);
