import {describe, expect, it} from 'vitest';
import type {Choice} from './choices';
import {matchChoices, visibleChoices} from './choices';

function choice(id: string, search = id): Choice {
  return {id, title: id, search};
}

const ids = (choices: Choice[]) => choices.map(c => c.id);

describe('visibleChoices', () => {
  const all = ['a', 'b', 'c', 'd', 'e', 'f'].map(id => choice(id));

  it('shows the first `limit` choices', () => {
    expect(ids(visibleChoices(all, undefined, 4))).toEqual([
      'a',
      'b',
      'c',
      'd',
    ]);
  });

  it('leaves the list alone when the selection is already shown', () => {
    expect(ids(visibleChoices(all, 'c', 4))).toEqual(['a', 'b', 'c', 'd']);
  });

  it('swaps a selection from further down into the last place', () => {
    expect(ids(visibleChoices(all, 'f', 4))).toEqual(['a', 'b', 'c', 'f']);
    expect(ids(visibleChoices(all, 'e', 1))).toEqual(['e']);
  });

  it('ignores a selection that is not a choice', () => {
    expect(ids(visibleChoices(all, 'zz', 2))).toEqual(['a', 'b']);
  });

  it('shows everything when there are fewer choices than the limit', () => {
    expect(ids(visibleChoices(all.slice(0, 2), 'b', 4))).toEqual(['a', 'b']);
  });
});

describe('matchChoices', () => {
  const voices = [
    choice('heart', 'Heart female American warm'),
    choice('michael', 'Michael male American'),
    choice('emma', 'Emma female British'),
  ];

  it('returns every choice for an empty or blank query', () => {
    expect(ids(matchChoices(voices, ''))).toEqual(['heart', 'michael', 'emma']);
    expect(ids(matchChoices(voices, '   '))).toEqual([
      'heart',
      'michael',
      'emma',
    ]);
  });

  it('matches parts of words, ignoring case', () => {
    expect(ids(matchChoices(voices, 'BRIT'))).toEqual(['emma']);
  });

  it('needs every word to match', () => {
    expect(ids(matchChoices(voices, 'female  american'))).toEqual(['heart']);
    expect(ids(matchChoices(voices, 'american warm'))).toEqual(['heart']);
    expect(ids(matchChoices(voices, 'male german'))).toEqual([]);
  });
});
