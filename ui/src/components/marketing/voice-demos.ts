/**
 * Voices offered on the homepage "Hear it" section. Each clip is a pre-recorded
 * file in public/demo-voices/<id>.mp3, so playing it costs no provider call.
 * Voices are Sarvam bulbul:v3 speakers. A card whose file is missing shows "Sample not added yet" instead of failing.
 */
export type DemoVoice = {
  id: string;
  name: string;
  language: "Hindi" | "Hinglish" | "English";
  gender: "Female" | "Male";
  /** The kind of business the sample line is from. */
  scene: string;
  /** What the clip says, shown under the name so the listener can follow along. */
  line: string;
};

export const DEMO_VOICES: DemoVoice[] = [
  { id: "hi-female-1", scene: "Clinic", name: "Priya", language: "Hindi", gender: "Female", line: "Namaste, main aapke clinic ki receptionist bol rahi hoon. Appointment book karni hai?" },
  { id: "hi-male-1", scene: "Salon", name: "Aditya", language: "Hindi", gender: "Male", line: "Namaste, aapka salon mein swagat hai. Aap kis din aana chahenge?" },
  { id: "hinglish-female-1", scene: "Clinic", name: "Ritu", language: "Hinglish", gender: "Female", line: "Hi, bilkul, Friday evening 5 baje ka slot free hai. Confirm kar du?" },
  { id: "hinglish-male-1", scene: "Restaurant", name: "Rahul", language: "Hinglish", gender: "Male", line: "Sir, aapki table for four ready hai, 8 baje ke liye. Koi special request?" },
  { id: "en-female-1", scene: "Appointments", name: "Neha", language: "English", gender: "Female", line: "Thanks for calling. I can reschedule that for you. Would morning or evening suit you better?" },
  { id: "en-male-1", scene: "Delivery", name: "Dev", language: "English", gender: "Male", line: "Good afternoon. Your order is on its way and should arrive within the hour." },
  { id: "hi-female-2", scene: "Restaurant", name: "Kavya", language: "Hindi", gender: "Female", line: "Namaste, aapka swagat hai. Aaj raat ke liye kitne logon ki table book karni hai?" },
  { id: "hi-male-2", scene: "Gym", name: "Rohan", language: "Hindi", gender: "Male", line: "Namaste, aap trial class ke liye kal subah ya shaam, kab aa sakte hain?" },
  { id: "hinglish-female-2", scene: "Salon", name: "Simran", language: "Hinglish", gender: "Female", line: "Hello ji, haircut aur spa dono ek saath book kar dun? Total do ghante lagenge." },
  { id: "hinglish-male-2", scene: "Real estate", name: "Amit", language: "Hinglish", gender: "Male", line: "Sir, wo flat abhi available hai. Aap Sunday ko site visit ke liye free hain?" },
  { id: "en-female-2", scene: "Dental clinic", name: "Tanya", language: "English", gender: "Female", line: "Your dental check-up is confirmed for Thursday at ten. I will send you a reminder." },
  { id: "en-male-2", scene: "Support", name: "Varun", language: "English", gender: "Male", line: "I am sorry about the delay. Let me check your booking and fix it right now." },
];
