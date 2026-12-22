export type Role = { id: number; code: string; name: string };

export const peoplePath = "/watch-demo/settings/people";
export const peopleKey = ["watch", "settings", "people"] as const;

export function roleName(roles: Pick<Role, "code" | "name">[], code: string) {
  return roles.find(role => role.code === code)?.name ?? code;
}
