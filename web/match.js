// app/match.py와 같은 규칙. 웹에서는 회사 조건을 서버에 보내지 않으려고 브라우저가 직접 고른다.
// 한쪽을 고치면 다른 쪽도 고친다. tests/test_publish.py가 두 결과를 견준다
const SOCIAL = '사회적기업, 장애인기업 등';
const SMALL = '소상공인·전통시장';
const PERSON = /위원단|평가위원|심사위원|멘토\s*모집|청소년|대학생|서포터즈|기자단|수강생|교육생|훈련생/;
const VISA = /비자|귀화|\bvisa\b|naturalization/i;
const STATED = /^(?:업력 (?<limit>\d+)년 미만|(?<future>예비 창업자만))?(?: \/ )?(?<who>기업만|개인, 학교만)?(?: \/ |$)/;
const AGE = /(\d{1,2})\s*년\s*(?:이내|미만|이하)/g;

export const split = words => [...new Set(words.split(/[,\n]/).map(w => w.trim()).filter(Boolean))];

function hits(words, item) {
  const text = [item.title, item.target, item.summary].map(x => x || '').join(' ');
  return split(words).filter(w => {
    const plain = w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    return new RegExp(/^[\x00-\x7f]*$/.test(w) ? `(?<![A-Za-z])${plain}(?![A-Za-z])` : plain, 'i').test(text);
  });
}

export const foundWords = (item, company) => hits(company.words, item);

/** 제목에 있는 빼는 낱말. 소상공인과 중소기업을 함께 받는 사업은 '소상공인'으로 빼지 않는다. */
function avoided(words, title) {
  const both = /중소기업|스타트업|벤처/.test(title.replaceAll('중소벤처기업부', ''));
  return hits(words, { title }).filter(w => !(w === '소상공인' && both));
}

function never(item) {
  const { title } = item, target = item.target || '';
  if (!/지원사업|(?:참여|참가|채용)\s*기업/.test(title)) {
    if (title.includes('채용')) return '채용';
    if (/입찰|용역/.test(title)) return '입찰';
  }
  if (/운영\s*(?:기관|파트너|사)\s*모집/.test(title) || (title.includes('주관기관') && ['kised', 'kstartup'].includes(item.source))) return '운영기관 모집';
  const who = target.match(STATED)?.groups.who;
  if (who === '개인, 학교만' || (who !== '기업만' && PERSON.test(title))) return '개인 대상';
  if (['사회적기업', '마을기업', '장애인기업', '여성기업'].includes(target)
      && /사회적|사회연대|마을기업|장애인\s*(?:기업|창업)|여성.{0,4}기업/.test(title)) return SOCIAL;
  if (VISA.test(title)) return '비자, 귀화';
  return title.includes('통합공고') ? '여러 사업 안내' : '';
}

/** 이 회사에게 접어 둘 이유. today는 'YYYY-MM-DD', rules는 서버가 준 지역과 업종 낱말. */
export function foldReason(item, company, today, rules) {
  const { title } = item, target = item.target || '';
  const reason = never(item);
  if (reason && !company.also.includes(reason)) return reason;
  const avoid = avoided(company.avoid, title);
  if (avoid.length) return `빼는 낱말: ${avoid[0]}`;

  const where = [item.region || '', title.match(/^\s*\[([^\]]*)\]/)?.[1] || '', item.source === 'sba' ? '서울' : ''].join(' ');
  const named = (list, text) => Object.keys(list).filter(k => new RegExp(list[k]).test(text));
  const regions = named(rules.regions, where);
  if (company.region && regions.length && !regions.includes(company.region) && !where.includes('전국')) return `${regions[0]} 지역 공고`;

  if (company.founded) {
    const { limit, future } = target.match(STATED)?.groups || {};
    if (future) return '예비 창업자 대상';
    const years = [...(limit ? title : `${title} ${target}`).matchAll(AGE)].map(m => +m[1]).concat(limit ? +limit : []);
    const age = today.slice(0, 4) - company.founded.slice(0, 4) - (today.slice(5) < company.founded.slice(5) ? 1 : 0);
    if (years.length && age >= Math.max(...years) && limit !== '10') return `업력 ${Math.max(...years)}년 이내 대상`;
    if (!limit && /예비\s*창업/.test(title) && !/초기|도약|기창업|창업\s*기업/.test(title)) return '예비 창업자 대상';
  }

  if (target === '소상공인' && company.trades.length && !company.trades.includes(SMALL)) return '소상공인 대상';
  const trades = named(rules.trades, title).filter(t => t !== SMALL || !/중소기업|벤처|스타트업|창업/.test(title));
  if (company.trades.length && trades.length && !trades.includes('AI·소프트웨어') && !trades.some(t => company.trades.includes(t))
      && !foundWords(item, company).length) return '다른 업종';
  return '';
}
