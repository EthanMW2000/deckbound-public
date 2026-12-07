export type Card = {
  id: string; game: string; name: string; clean_name: string; type: string; supertype: string | null;
  rarity: string; domains: string[]; energy: number | null; might: number | null; power: number | null;
  text: string; set_code: string; set_name: string; num: number | null; tags: string[]; img_url: string;
  variant: string; finishes: string[]; orientation: string; price: number | null; price_foil: number | null;
  owned: number;
};
export type Person = { id: string; display_name: string };
export type Me = { user_id: string; username: string; display_name: string };
export type Copy = {
  id: string; card: Card; finish: string; owner_id: string | null; owner_name: string | null; deck_id: string | null;
  deck_name: string | null; qty: number; notes: string; updated_at: string;
};
export type Zone = "main" | "rune" | "battlefield" | "side";
export type DeckLine = { card: Card; zone: Zone; qty: number; have: number; sleeved: number; reserved: number };
export type Problem = { message: string; card_id: string | null };
export type DeckStatus = "built" | "idea";
export type Deck = {
  id: string; game: string; name: string; owner_id: string | null; owner_name: string | null; status: DeckStatus;
  legend: Card | null; champion: Card | null; notes: string; cards: DeckLine[]; problems: Problem[];
  missing: number; value: number; updated_at: string;
};
export type DeckSummary = {
  id: string; game: string; name: string; owner_id: string | null; owner_name: string | null; status: DeckStatus;
  legend: Card | null; legal: boolean; count: number; missing: number; updated_at: string;
};
export type Summary = { owner_id: string | null; owner_name: string; cards: number; unique: number; value: number };
export type Activity = { at: string; who: string; message: string };
export type Turn = { role: "user" | "assistant"; content: string };
export type Pick = { card: Card; score: number; reasons: string[]; have: number; in_deck: number; play_rate: number | null };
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
