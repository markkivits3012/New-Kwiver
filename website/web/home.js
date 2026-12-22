// Public page: the published courses, and a contact address if there is one.
fetch("/api/info").then((r) => r.json()).then(({ courses, contact }) => {
  const list = document.getElementById("courseList");
  for (const c of courses) {
    const li = document.createElement("li");
    li.textContent = c.name;
    const s = document.createElement("span");
    s.textContent = `${c.holes} holes`;
    li.append(s);
    list.append(li);
  }
  if (contact) {
    const a = document.createElement("a");
    a.href = `mailto:${contact}`;
    a.textContent = contact;
    document.getElementById("contact").append(a);
  }
}).catch(() => {});
