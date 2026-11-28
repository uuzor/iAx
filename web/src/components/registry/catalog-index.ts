const componentPaths = Object.keys(
  import.meta.glob("../ui/*.tsx"),
);

export const CATALOG_INDEX = componentPaths
  .map((path) => {
    const id = path.split("/").pop()?.replace(/\.tsx$/, "") || "";
    const name = id
      .split(/[-_]/)
      .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
      .join(" ");

    return {
      id,
      name,
      category: /motion|animated|spring|glitch|velocity/i.test(id) ? "Motion" : "UI",
    };
  })
  .sort((left, right) => left.name.localeCompare(right.name));
