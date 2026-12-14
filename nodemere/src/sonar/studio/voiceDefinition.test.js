import test from 'node:test';
import assert from 'node:assert/strict';
import { buildToneDirection, composeDescription, describeToneWeights, inferLoudnessFromToneWeights } from './voiceDefinition.js';

test('guided choices become natural voice direction, never invented provider parameters', () => {
  const description=composeDescription({gender:'Female',age:'Mature',accent:'Irish',subAccent:'Dublin',toneWeights:{Calm:70,Caring:35}},'');
  for (const part of ['mature female','speak with a natural dublin accent','steady, unhurried pace','acknowledge concerns with audible warmth']) assert.ok(description.toLowerCase().includes(part));
  assert.ok(description.length >= 20 && description.length <= 1000);
});
test('voice prompts name selected regional accents directly', () => {
  assert.match(composeDescription({accents:[{accent:'American',subAccent:'New England'}]},''), /Speak with a natural New England accent\./);
  assert.match(composeDescription({accents:[{accent:'American'},{accent:'American',subAccent:'New York'}]},''), /Speak with a natural New York accent\./);
  assert.match(composeDescription({accents:[{accent:'American'}]},''), /Speak with a natural American accent\./);
  assert.match(composeDescription({accents:[{accent:'American',subAccent:'Midwest'},{accent:'British',subAccent:'Yorkshire'}]},''), /Blend a natural Midwestern American accent and a natural Yorkshire accent/);
});
test('additional direction preserves the generated definition', () => {
  const values={gender:'Male',toneWeights:{}};
  assert.equal(composeDescription(values,'  Gentle pauses.  '),composeDescription(values,'')+'\n\nGentle pauses.');
  assert.ok(composeDescription(values,'').startsWith('An adult male voice.'));
});
test('tone weights keep a compact UI summary without driving prompt prose', () => {
  assert.equal(describeToneWeights({Friendly:25,Caring:90,Calm:0,Serious:60}),'caring strong, professional leading, friendly accent');
  assert.match(composeDescription({toneWeights:{Serious:100}},''), /Keep articulation crisp and phrasing composed throughout/);
});
test('tone direction uses each active level and omits traits set to none', () => {
  const direction = buildToneDirection({Calm:100, Serious:50, Playful:25, Motivational:0});
  assert.equal(direction, 'Keep a steady, unhurried pace throughout, with space after key details. Speak clearly and confidently when explaining details. Add a hint of playful inflection in the greeting.');
  assert.match(buildToneDirection({Calm:100, Playful:100}), /steady, unhurried pace.*lively, conversational inflection/);
  assert.equal(buildToneDirection({Playful:0}, 'Playful'), '');
});
test('tone weights infer a real ElevenLabs loudness value', () => {
  assert.equal(inferLoudnessFromToneWeights({Motivational:80,Playful:40}),.4);
  assert.equal(inferLoudnessFromToneWeights({Calm:80,Serious:40}),-.2);
  assert.equal(inferLoudnessFromToneWeights({}),.25);
});
