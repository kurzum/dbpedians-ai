"use strict";
const form = document.querySelector("#profile-template");
const preview = document.querySelector("#profile-json");
form.addEventListener("submit", (event) => {
  event.preventDefault();
  const data = new FormData(form);
  const slug = data.get("slug");
  const source = new URL(data.get("url"));
  if (!["http:", "https:"].includes(source.protocol) || source.username || source.password) {
    preview.value = "Use a public HTTP(S) URL without credentials.";
    return;
  }
  if (!source.hash) source.hash = "me";
  const profile = {
    "@context": "https://kurzum.github.io/dbpedians/context.json",
    "@id": source.href,
    "@type": "Person",
    name: data.get("name").trim(),
    "owl:sameAs": "https://dbpedians.dbpedia.org/id/" + slug + "#me"
  };
  preview.value = JSON.stringify(profile, null, 2) + "\n";
  const objectURL = URL.createObjectURL(new Blob([preview.value], {type: "application/ld+json"}));
  const link = document.createElement("a");
  link.href = objectURL;
  link.download = "profile.jsonld";
  link.click();
  setTimeout(() => URL.revokeObjectURL(objectURL), 1000);
});
