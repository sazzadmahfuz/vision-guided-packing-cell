// The steps of one box on the V2 cell, in the words of the screens. Data only: no page, no requests.
// The codes are the ones the backend reports (control/v2_states.py). The run drives the three conveyors;
// the three steps of the arms are done by hand, and the run waits there for Resume.
export const STEPS_V2 = ["BOX_TO_NOVA", "FEED_CANDY", "NOVA_PLACE_CANDY", "BOX_TO_M1", "FEED_CARD", "M1_PLACE_CARD", "M1_CLOSE_LID", "BOX_OUT"];
export const HAND_STEPS_V2 = ["NOVA_PLACE_CANDY", "M1_PLACE_CARD", "M1_CLOSE_LID"];
export const STEP_LABELS_V2 = {
  BOX_TO_NOVA: "Box to the Nova 2", FEED_CANDY: "Feed candies", NOVA_PLACE_CANDY: "Candies into the box",
  BOX_TO_M1: "Box to the M1 Pro", FEED_CARD: "Feed a card", M1_PLACE_CARD: "Card into the box",
  M1_CLOSE_LID: "Close the lid", BOX_OUT: "Box out",
};
export const STEP_WORDS_V2 = {
  BOX_TO_NOVA: "long conveyor runs until the sensor at the Nova 2 sees the box",
  FEED_CANDY: "Belt A (candy) runs until the camera sees the candies in their area",
  NOVA_PLACE_CANDY: "the Nova 2 puts the two candies in; by hand: put them in, then Resume",
  BOX_TO_M1: "long conveyor runs until the sensor at the M1 Pro sees the box",
  FEED_CARD: "Belt B (cards) runs until the camera sees a card in its area",
  M1_PLACE_CARD: "the M1 Pro puts the card in; by hand: put it in, then Resume",
  M1_CLOSE_LID: "the M1 Pro puts the lid on; by hand: put it on, then Resume",
  BOX_OUT: "long conveyor runs until the box has left the sensor at the M1 Pro",
};
export const STATE_LABELS_V2 = {
  BOX_TO_NOVA: "Box to the Nova 2", FEED_CANDY: "Feeding candies", NOVA_PLACE_CANDY: "Candies into the box",
  BOX_TO_M1: "Box to the M1 Pro", FEED_CARD: "Feeding a card", M1_PLACE_CARD: "Card into the box",
  M1_CLOSE_LID: "Closing the lid", BOX_OUT: "Box leaves",
};
// What to do after a pause of the V2 run; the reason is "reason" or "reason: detail" (control/v2_states.py).
export const PAUSE_NEXT_V2 = {
  "by hand": "do this step by hand; Resume then goes on with the next step",
  "box did not reach the Nova 2": "see that the long conveyor turned the right way; put the box at the sensor at the Nova 2",
  "box did not reach the M1 Pro": "see that the long conveyor turned the right way; put the box at the sensor at the M1 Pro",
  "candy missing": "lay the candies on Belt A (candy), close together, or move them into their area (Vision screen)",
  "card missing": "lay a card on Belt B (cards) or move it into its area (Vision screen)",
  "box did not leave": "take the box off the long conveyor at the M1 Pro",
};
export function pauseNextV2(reason) {
  const said = String(reason || "");
  const key = Object.keys(PAUSE_NEXT_V2).find((text) => said === text || said.startsWith(`${text}:`));
  return key ? PAUSE_NEXT_V2[key] : null;
}
