export type Game = "riftbound" | "magic";
export type DeckFormat = "standard" | "commander" | "constructed";

export type Card = {
  id: string; game: Game; name: string; clean_name: string; type: string; supertype: string | null;
  rarity: string; domains: string[]; energy: number | null; might: number | null; power: number | null;
  text: string; set_code: string; set_name: string; num: number | null; tags: string[]; img_url: string;
  variant: string; finishes: string[]; orientation: string; price: number | null; price_foil: number | null; price_etched: number | null;
  owned: number; extra: Record<string, unknown>;
};
export type Person = { id: string; display_name: string };
export type WorkspaceKind = "household" | "personal";
export type Me = {
  id: string; user_id: string; username: string; display_name: string; is_admin: boolean;
  workspace: { id: string; name: string; kind: WorkspaceKind; member_count: number };
  capabilities: { ai_coach: boolean; catalog_sync: boolean; manage_invites: boolean; tabletop?: boolean; games?: Game[] };
};
export type Invite = {
  id: string; label: string | null; workspace_id: string | null; workspace_kind: WorkspaceKind;
  max_uses: number; uses: number; expires_at: string | null; created_by: string | null;
  revoked_at: string | null; created_at: string;
};
export type AdminWorkspace = {
  id: string; name: string; kind: WorkspaceKind; member_count: number; members: string[];
  ai_coach_enabled: boolean; created_at: string;
};
export type Copy = {
  id: string; card: Card; finish: string; owner_id: string | null; owner_name: string | null; deck_id: string | null;
  deck_name: string | null; qty: number; notes: string; updated_at: string;
};
export type Zone = "main" | "rune" | "battlefield" | "side" | "commander";
export type FriendHave = { name: string; qty: number };
export type DeckLine = { card: Card; zone: Zone; qty: number; have: number; sleeved: number; reserved: number; friends?: FriendHave[] };
export type Problem = { message: string; card_id: string | null };
export type DeckStatus = "built" | "idea";
export type Deck = {
  id: string; game: Game; format: DeckFormat; name: string; owner_id: string | null; owner_name: string | null; status: DeckStatus; collection_verified: boolean;
  legend: Card | null; champion: Card | null; notes: string; cards: DeckLine[]; problems: Problem[];
  missing: number; value: number; updated_at: string;
};
export type DeckSummary = {
  id: string; game: Game; format: DeckFormat; name: string; owner_id: string | null; owner_name: string | null; status: DeckStatus; collection_verified: boolean;
  legend: Card | null; legal: boolean | null; count: number; missing: number; updated_at: string;
};
export type Summary = { owner_id: string | null; owner_name: string; cards: number; unique: number; value: number };
export type Activity = { at: string; who: string; message: string };
export type Turn = { role: "user" | "assistant"; content: string };
export type Pick = { card: Card; score: number; reasons: string[]; have: number; in_deck: number; can_add: boolean; play_rate: number | null };
export type DeckStats = {
  types: Record<string, number>; curve: number[]; avg_energy: number | null; interaction: number; draw: number;
  fast: number; power_need: Record<string, number>; runes: Record<string, number>; warnings: string[];
};
export type Suggestions = { stats: DeckStats; picks: Pick[]; staples: Pick[]; tournament_decks: number | null };

export type AutoStyle = "balanced" | "aggressive" | "defensive" | "spells" | "big";

export type Guide = {
  basics: string[]; deck_rules: string[]; keywords: Record<string, string>; rules_url: string;
  domains: { name: string; style: string; examples: Card[] }[];
};
