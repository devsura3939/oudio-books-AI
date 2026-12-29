(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    else root.EngbotChapterContext = api;
})(typeof globalThis === 'undefined' ? this : globalThis, function () {
    'use strict';

    const VERSION = 'chapter-context-v1';

    // 36 high-impact English polysemes with chapter-wide + paragraph-local disambiguation
    const POLYSEME_LEXICON = {
        bank: {
            pattern: /\b(?:river)?banks?\b/gi,
            senses: [
                {
                    id: 'riverbank', ka: 'ნაპირი', label: 'river', kaStems: ['ნაპირ'],
                    strongPhrases: [/\briver\s*bank\b/gi, /\blower\s+bank\b/gi, /\bupper\s+bank\b/gi, /\bfar\s+bank\b/gi, /\bopposite\s+bank\b/gi, /\bmuddy\s+bank\b/gi, /\balong\s+the\s+bank\b/gi, /\bon\s+the\s+bank\b/gi, /\bof\s+the\s+lower\s+bank\b/gi],
                    signals: ['river', 'water', 'shore', 'current', 'barge', 'boat', 'vessel', 'reed', 'reeds', 'mud', 'silt', 'bridge', 'willow', 'flood', 'tide', 'embankment', 'upstream', 'downstream', 'wharf', 'quay', 'canal', 'harbor', 'harbour', 'ferry', 'stream', 'mist', 'pier', 'waterfront'],
                },
                {
                    id: 'financial_bank', ka: 'ბანკი', label: 'finance', kaStems: ['ბანკ'],
                    strongPhrases: [/\bbank\s+vault\b/gi, /\bmerchant(?:'s)?\s+bank\b/gi, /\bcentral\s+bank\b/gi, /\bbank\s+account\b/gi, /\bbank\s+notes?\b/gi, /\bvault\s+of\s+the\s+bank\b/gi, /\bbanking\s+house\b/gi],
                    signals: ['vault', 'loan', 'loans', 'account', 'credit', 'deposit', 'teller', 'banker', 'merchant', 'debt', 'money', 'ledger', 'interest', 'mint', 'currency', 'mortgage', 'treasury', 'gold', 'coin', 'coins', 'capital'],
                },
            ],
        },
        order: {
            pattern: /\borders?\b/gi,
            senses: [
                {
                    id: 'brotherhood_order', ka: 'ორდენი', label: 'society', kaStems: ['ორდენ'], titleCaseBonus: 7,
                    strongPhrases: [/\bthe\s+Order\b/g, /\bOrder(?:'s|s')\b/g, /\bElder\s+of\s+the\s+Order\b/gi, /\bmembers?\s+of\s+the\s+Order\b/gi, /\bsecret\s+order\b/gi, /\bancient\s+order\b/gi],
                    signals: ['brotherhood', 'council', 'vow', 'initiate', 'oath', 'guild', 'lodge', 'member', 'members', 'keeper', 'seal', 'ritual', 'speaker', 'elder', 'magistrate', 'cloak', 'hooded', 'sacred', 'monastery', 'chapter'],
                },
                {
                    id: 'command_order', ka: 'ბრძანება', label: 'command', kaStems: ['ბრძანებ'],
                    strongPhrases: [/\bgave\s+(?:an?|the)\s+order\b/gi, /\bissued\s+(?:an?|the)\s+order\b/gi, /\bstrict\s+order\b/gi, /\bunder\s+orders\b/gi, /\bfollow\s+orders\b/gi, /\bobey\s+(?:the\s+)?orders?\b/gi, /\bby\s+order\s+of\b/gi],
                    signals: ['obey', 'command', 'commander', 'military', 'officer', 'soldier', 'soldiers', 'arrest', 'march', 'guard', 'regiment', 'captain', 'decree'],
                },
                {
                    id: 'tidiness_order', ka: 'წესრიგი', label: 'tidiness', kaStems: ['წესრიგ'],
                    strongPhrases: [/\blaw\s+and\s+order\b/gi, /\bpublic\s+order\b/gi, /\brestore\s+order\b/gi, /\bkeep\s+order\b/gi, /\bin\s+order\s+to\b/gi, /\bout\s+of\s+order\b/gi, /\border\s+over\s+chaos\b/gi, /\bsocial\s+order\b/gi, /\bkind\s+of\s+order\b/gi, /\bfirst\s+order\s+of\s+business\b/gi, /\bnew\s+order\b/gi, /\bexisting\s+order\b/gi, /\bestablished\s+order\b/gi, /\bmoral\s+order\b/gi],
                    signals: ['chaos', 'disorder', 'neat', 'tidy', 'sequence', 'alphabetical', 'harmony', 'discipline', 'arranged', 'civil', 'society', 'institution'],
                },
            ],
        },
        league: {
            pattern: /\bleagues?\b/gi,
            senses: [
                {
                    id: 'organization_league', ka: 'ორდენი/ლიგა', label: 'fellowship', kaStems: ['ორდენ', 'ლიგ'], titleCaseBonus: 7,
                    strongPhrases: [/\bthe\s+League\b/g, /\bLeague\s+of\b/gi, /\bmembers?\s+of\s+the\s+League\b/gi, /\bin\s+league\s+with\b/gi],
                    signals: ['brotherhood', 'pilgrim', 'pilgrims', 'council', 'alliance', 'fellowship', 'federation', 'pact', 'member', 'speaker', 'journey'],
                },
                {
                    id: 'distance_league', ka: 'მილი/ლიე', label: 'distance', kaStems: ['მილ', 'ლიე'],
                    strongPhrases: [/\bleagues?\s+away\b/gi, /\bleagues?\s+from\b/gi, /\bthree\s+leagues\b/gi, /\bseven\s+leagues\b/gi, /\btwenty\s+thousand\s+leagues\b/gi],
                    signals: ['miles', 'fathoms', 'distance', 'sea', 'nautical', 'rode', 'marched', 'south', 'north', 'east', 'west', 'coast', 'horizon'],
                },
            ],
        },
        speaker: {
            pattern: /\bspeakers?\b/gi,
            senses: [
                {
                    id: 'orator_speaker', ka: 'მომხსენებელი', label: 'person', kaStems: ['მომხსენებელ', 'მომხსენებლ', 'სპიკერ'], titleCaseBonus: 7,
                    strongPhrases: [/\bthe\s+Speaker\b/g, /\bSpeaker\s+of\s+the\b/gi, /\bSpeaker\s+spoke\b/gi, /\bSpeaker\s+addressed\b/gi],
                    signals: ['hall', 'podium', 'council', 'addressed', 'voice', 'assembly', 'parliament', 'chamber', 'speech', 'audience', 'elder', 'magistrate', 'crowd', 'orator', 'order', 'league', 'debate'],
                },
                {
                    id: 'audio_speaker', ka: 'დინამიკი', label: 'audio', kaStems: ['დინამიკ'],
                    strongPhrases: [/\bloud\s*speaker\b/gi, /\bradio\s+speaker\b/gi, /\bthrough\s+the\s+speaker\b/gi, /\bcrackled\s+from\s+the\s+speaker\b/gi],
                    signals: ['radio', 'audio', 'volume', 'wire', 'stereo', 'bluetooth', 'static', 'crackled', 'amplifier', 'microphone', 'broadcast', 'electronic'],
                },
            ],
        },
        spring: {
            pattern: /\b(?:main|hair)?springs?\b/gi,
            senses: [
                {
                    id: 'mechanical_spring', ka: 'ზამბარა', label: 'coil', kaStems: ['ზამბარ'],
                    strongPhrases: [/\bcoiled\s+(?:steel\s+)?spring\b/gi, /\bsteel\s+spring\b/gi, /\bmain\s*spring\b/gi, /\bhair\s*spring\b/gi, /\bwatch\s+spring\b/gi, /\bclock\s+spring\b/gi, /\bwound\s+spring\b/gi, /\bbrass\s+spring\b/gi],
                    signals: ['watch', 'clock', 'clockmaker', 'watchmaker', 'steel', 'coil', 'coiled', 'wound', 'tension', 'brass', 'gear', 'gears', 'cog', 'cogs', 'escapement', 'mechanism', 'metal', 'snap', 'pendulum', 'bench', 'tick', 'ticking'],
                },
                {
                    id: 'season_spring', ka: 'გაზაფხული', label: 'season', kaStems: ['გაზაფხულ'],
                    strongPhrases: [/\bspring\s+thaw\b/gi, /\bearly\s+spring\b/gi, /\blate\s+spring\b/gi, /\bevery\s+spring\b/gi, /\beach\s+spring\b/gi, /\bspring\s+(?:rain|showers?|storms?|wind|breeze|mud|mist|fog|skies|sky|sun|morning|evening|dusk|twilight|flood|air)\b/gi, /\bin\s+spring\b/gi, /\bthat\s+spring\b/gi],
                    signals: ['thaw', 'thawing', 'snow', 'snowmelt', 'meltwater', 'melt', 'melting', 'winter', 'summer', 'autumn', 'bloom', 'blossom', 'blossoms', 'april', 'march', 'may', 'frost', 'buds', 'season', 'swollen', 'rain', 'shower', 'showers', 'storm', 'storms', 'breeze', 'sleet', 'shelter', 'overcoat'],
                },
                {
                    id: 'water_spring', ka: 'წყარო', label: 'water_source', kaStems: ['წყარო'],
                    strongPhrases: [/\bhot\s+spring\b/gi, /\bcold\s+spring\b/gi, /\bmountain\s+spring\b/gi, /\bmineral\s+spring\b/gi, /\bfresh\s+spring\b/gi, /\bspring\s+water\b/gi],
                    signals: ['mineral', 'well', 'bubbled', 'gushed', 'fountain', 'drink', 'thirst', 'clear', 'limestone', 'hillside'],
                },
            ],
        },
        vessel: {
            pattern: /\bvessels?\b/gi,
            senses: [
                {
                    id: 'ship_vessel', ka: 'ხომალდი', label: 'ship', kaStems: ['ხომალდ', 'გემ', 'ნავ'],
                    strongPhrases: [/\briver\s+vessel\b/gi, /\bsailing\s+vessel\b/gi, /\bmerchant\s+vessel\b/gi, /\bboard(?:ed)?\s+the\s+vessel\b/gi, /\bmoored\s+vessel\b/gi],
                    signals: ['river', 'sea', 'sail', 'barge', 'prow', 'bow', 'hull', 'deck', 'harbor', 'harbour', 'dock', 'wharf', 'crew', 'captain', 'cargo', 'anchor', 'oars', 'moored', 'voyage', 'current', 'bank', 'water'],
                },
                {
                    id: 'container_vessel', ka: 'ჭურჭელი', label: 'container', kaStems: ['ჭურჭელ', 'ჭურჭლ'],
                    strongPhrases: [/\bclay\s+vessel\b/gi, /\bglass\s+vessel\b/gi, /\bearthen\s+vessel\b/gi, /\bbronze\s+vessel\b/gi, /\bempty\s+vessel\b/gi],
                    signals: ['clay', 'glass', 'pour', 'poured', 'wine', 'oil', 'cup', 'jar', 'earthen', 'ceramic', 'liquid', 'altar', 'table'],
                },
                {
                    id: 'blood_vessel', ka: 'სისხლძარღვი', label: 'anatomy', kaStems: ['სისხლძარღვ'],
                    strongPhrases: [/\bblood\s+vessels?\b/gi, /\bcoronary\s+vessels?\b/gi, /\bcapillary\s+vessels?\b/gi, /\bpulmonary\s+vessels?\b/gi, /\bvessel\s+walls?\b/gi, /\bruptured\s+vessels?\b/gi, /\bconstricted\s+vessels?\b/gi, /\bdilated\s+vessels?\b/gi, /\bvascular\s+vessels?\b/gi, /\bnarrow\s+vessels?\b/gi],
                    signals: ['blood', 'artery', 'arteries', 'vein', 'veins', 'pulse', 'surgeon', 'medical', 'medicine', 'bleed', 'bleeding', 'patient', 'patients', 'hospital', 'clinic', 'clinical', 'heart', 'cardiac', 'cardiology', 'coronary', 'vascular', 'capillary', 'aorta', 'oxygen', 'circulation', 'clot', 'aneurysm', 'tissue', 'organ', 'cell', 'cells', 'doctor', 'physician', 'diagnosis', 'hemorrhage', 'biopsy', 'pathology', 'spasm', 'lesion', 'benign', 'antiviral', 'aspirin', 'mg', 'fever', 'strain'],
                },
            ],
        },
        sentence: {
            pattern: /\bsentences?\b/gi,
            senses: [
                {
                    id: 'legal_sentence', ka: 'განაჩენი', label: 'verdict', kaStems: ['განაჩენ', 'სასჯელ'],
                    strongPhrases: [/\bprison\s+sentence\b/gi, /\bdeath\s+sentence\b/gi, /\bpass(?:ed)?\s+sentence\b/gi, /\bpronounce(?:d)?\s+(?:the\s+)?sentence\b/gi, /\bserve(?:d|ing)?\s+(?:a|his|her|the)\s+sentence\b/gi, /\bheavy\s+sentence\b/gi, /\bharsh\s+sentence\b/gi],
                    signals: ['court', 'courtroom', 'judge', 'magistrate', 'prison', 'cell', 'trial', 'verdict', 'guilty', 'exile', 'execution', 'condemned', 'bars', 'crime', 'charge', 'imprisonment', 'warden', 'bailiff'],
                },
                {
                    id: 'grammatical_sentence', ka: 'წინადადება', label: 'text', kaStems: ['წინადადებ'],
                    strongPhrases: [/\bfinish(?:ed)?\s+(?:his|her|the)\s+sentence\b/gi, /\bhalf-?finished\s+sentence\b/gi, /\bfirst\s+sentence\b/gi, /\blast\s+sentence\b/gi, /\bwritten\s+sentence\b/gi],
                    signals: ['word', 'words', 'paragraph', 'page', 'book', 'grammar', 'clause', 'ink', 'manuscript', 'notebook', 'phrase', 'comma'],
                },
            ],
        },
        watch: {
            pattern: /\bwatch(?:es)?\b/gi,
            senses: [
                {
                    id: 'pocket_watch', ka: 'ჯიბის საათი', label: 'timepiece', kaStems: ['საათ'],
                    strongPhrases: [/\bpocket\s+watch\b/gi, /\bbrass\s+watch\b/gi, /\bsilver\s+watch\b/gi, /\bgold\s+watch\b/gi, /\bwatch\s+chain\b/gi, /\bwatch\s+case\b/gi, /\bwatch\s+dial\b/gi, /\bwound\s+(?:the|his|her)\s+watch\b/gi, /\bstopped\s+watch\b/gi, /\bticking\s+watch\b/gi],
                    signals: ['pocket', 'chain', 'tick', 'ticking', 'clock', 'clockmaker', 'watchmaker', 'spring', 'dial', 'brass', 'silver', 'gear', 'escapement', 'bench', 'timepiece', 'pendulum', 'minute', 'hour'],
                },
                {
                    id: 'guard_watch', ka: 'გუშაგობა/სადარაჯო', label: 'vigil', kaStems: ['გუშაგ', 'სადარაჯო', 'მორიგეობ'],
                    strongPhrases: [/\bnight\s+watch\b/gi, /\bkeep\s+watch\b/gi, /\bkept\s+watch\b/gi, /\bstand\s+watch\b/gi, /\bon\s+watch\b/gi, /\bcity\s+watch\b/gi],
                    signals: ['sentry', 'guard', 'guards', 'patrol', 'tower', 'post', 'shift', 'vigil', 'bell', 'fortress', 'ramparts', 'garrison'],
                },
            ],
        },
        passage: {
            pattern: /\bpassages?\b/gi,
            senses: [
                {
                    id: 'corridor_passage', ka: 'დერეფანი/გასასვლელი', label: 'corridor', kaStems: ['დერეფან', 'დერეფნ', 'გასასვლელ'],
                    strongPhrases: [/\bnarrow\s+(?:stone\s+)?passage\b/gi, /\bstone\s+passage\b/gi, /\bsecret\s+passage\b/gi, /\bdark\s+passage\b/gi, /\bunderground\s+passage\b/gi, /\bvaulted\s+passage\b/gi, /\bdown\s+the\s+passage\b/gi, /\bthrough\s+the\s+passage\b/gi],
                    signals: ['narrow', 'stone', 'corridor', 'hallway', 'stairs', 'underground', 'secret', 'wall', 'walls', 'torch', 'door', 'cellar', 'tunnel', 'arch', 'footsteps', 'damp', 'escape', 'prison', 'cell'],
                },
                {
                    id: 'voyage_passage', ka: 'მგზავრობა/გადაცურვა', label: 'voyage', kaStems: ['მგზავრობ', 'გადაცურვ', 'გადასვლ'],
                    strongPhrases: [/\bsafe\s+passage\b/gi, /\bbooked\s+passage\b/gi, /\bpaid\s+(?:for\s+)?passage\b/gi, /\bsea\s+passage\b/gi],
                    signals: ['ticket', 'fare', 'captain', 'voyage', 'crossing', 'harbor', 'board', 'sail', 'ship', 'port', 'border'],
                },
                {
                    id: 'text_passage', ka: 'ნაწყვეტი', label: 'excerpt', kaStems: ['ნაწყვეტ', 'მონაკვეთ'],
                    strongPhrases: [/\bthis\s+passage\b/gi, /\bread\s+the\s+passage\b/gi, /\bfamous\s+passage\b/gi, /\bpassage\s+from\b/gi],
                    signals: ['book', 'text', 'page', 'quote', 'chapter', 'scripture', 'poem', 'manuscript', 'paragraph', 'author', 'volume'],
                },
            ],
        },
        court: {
            pattern: /\bcourts?\b|\bcourtrooms?\b|\bcourtyards?\b/gi,
            senses: [
                {
                    id: 'courtroom_legal', ka: 'სასამართლო', label: 'law', kaStems: ['სასამართლო'],
                    strongPhrases: [/\bin\s+court\b/gi, /\bbefore\s+the\s+court\b/gi, /\bhigh\s+court\b/gi, /\bcourt\s+of\s+law\b/gi, /\bcourt\s+clerk\b/gi, /\bcourt\s+order\b/gi],
                    signals: ['judge', 'magistrate', 'trial', 'jury', 'sentence', 'charge', 'charges', 'verdict', 'witness', 'lawyer', 'bailiff', 'prosecutor', 'defendant', 'law', 'justice', 'prison', 'cell', 'testify', 'guilty'],
                },
                {
                    id: 'royal_court', ka: 'სამეფო კარი', label: 'royal', kaStems: ['სამეფო კარ', 'კარისკაც'],
                    strongPhrases: [/\broyal\s+court\b/gi, /\bking(?:'s)?\s+court\b/gi, /\bimperial\s+court\b/gi, /\bpalace\s+court\b/gi, /\bducal\s+court\b/gi, /\bdiplomatic\s+court\b/gi, /\bcourt\s+intrigue\b/gi, /\bcourt\s+etiquette\b/gi, /\bcourt\s+ceremony\b/gi, /\bcourt\s+of\s+(?:versailles|vienna|the\s+king|the\s+queen|the\s+emperor|the\s+tsar)\b/gi, /\bat\s+court\b/gi],
                    signals: ['king', 'queen', 'palace', 'throne', 'noble', 'nobles', 'nobility', 'lord', 'duke', 'duchess', 'courtier', 'courtiers', 'crown', 'royal', 'monarch', 'prince', 'princess', 'chamberlain', 'emperor', 'empress', 'ambassador', 'envoy', 'diplomat', 'diplomatic', 'treaty', 'chancellor', 'sovereign', 'aristocracy', 'baron', 'count', 'earl', 'dynasty', 'coronation', 'realm', 'subject', 'subjects', 'estate', 'estates', 'imperial'],
                },
                {
                    id: 'courtyard', ka: 'ეზო', label: 'yard', kaStems: ['ეზო'],
                    strongPhrases: [/\binner\s+court\b/gi, /\bouter\s+court\b/gi, /\bpaved\s+court\b/gi, /\bstone\s+court\b/gi],
                    signals: ['fountain', 'garden', 'archway', 'paved', 'square', 'gates', 'balcony'],
                },
            ],
        },
        charge: {
            pattern: /\bcharges?\b/gi,
            senses: [
                {
                    id: 'legal_charge', ka: 'ბრალდება', label: 'accusation', kaStems: ['ბრალდებ'],
                    strongPhrases: [/\bon\s+(?:a\s+)?charge\s+of\b/gi, /\bthe\s+charges?\s+against\b/gi, /\bface\s+charges?\b/gi, /\bread\s+the\s+charge\b/gi, /\bformal\s+charge\b/gi, /\bgrave\s+charge\b/gi, /\banswer\s+the\s+charge\b/gi],
                    signals: ['court', 'courtroom', 'judge', 'magistrate', 'trial', 'arrest', 'guilty', 'prison', 'cell', 'crime', 'treason', 'heresy', 'indictment', 'witness', 'verdict', 'sentence', 'accused'],
                },
                {
                    id: 'military_charge', ka: 'შეტევა/იერიში', label: 'attack', kaStems: ['შეტევ', 'იერიშ'],
                    strongPhrases: [/\bled\s+the\s+charge\b/gi, /\bcavalry\s+charge\b/gi, /\bbayonet\s+charge\b/gi, /\bsounded\s+the\s+charge\b/gi],
                    signals: ['cavalry', 'bayonet', 'enemy', 'battle', 'trumpet', 'horse', 'sword', 'infantry', 'soldiers', 'regiment'],
                },
                {
                    id: 'electric_charge', ka: 'მუხტი', label: 'energy', kaStems: ['მუხტ'],
                    strongPhrases: [/\belectric\s+charge\b/gi, /\bpowder\s+charge\b/gi, /\bexplosive\s+charge\b/gi],
                    signals: ['electric', 'battery', 'volt', 'powder', 'dynamite', 'blast', 'fuse', 'spark', 'positive', 'negative'],
                },
                {
                    id: 'responsibility_charge', ka: 'პასუხისმგებლობა/ხელმძღვანელობა', label: 'responsibility', kaStems: ['პასუხისმგებ', 'ხელმძღვანელ', 'უფროს'],
                    strongPhrases: [/\bin\s+charge\s+of\b/gi, /\btake\s+charge\s+of\b/gi, /\bput\s+in\s+charge\b/gi, /\bperson\s+in\s+charge\b/gi, /\bplaced\s+in\s+charge\b/gi],
                    signals: ['ward', 'nurse', 'manager', 'leader', 'institution', 'department', 'responsibility', 'staff'],
                },
            ],
        },
        grave: {
            pattern: /\bgraves?\b|\bgravely\b/gi,
            senses: [
                {
                    id: 'solemn_grave', ka: 'მძიმე/სერიოზული', label: 'solemn', kaStems: ['მძიმე', 'სერიოზულ', 'პირქუშ', 'მკაცრ'],
                    strongPhrases: [/\bgrave\s+(?:voice|face|expression|matter|danger|error|concern|tone|silence|look|warning|charge|offense|offence|crime|risk|nod)\b/gi, /\bgrew\s+grave\b/gi, /\blooked\s+grave\b/gi, /\bgravely\b/gi],
                    signals: ['voice', 'face', 'expression', 'matter', 'danger', 'tone', 'silence', 'warning', 'charge', 'court', 'judge', 'magistrate', 'solemn', 'serious'],
                },
                {
                    id: 'burial_grave', ka: 'საფლავი', label: 'tomb', kaStems: ['საფლავ'],
                    strongPhrases: [/\bdug\s+(?:a|the)\s+grave\b/gi, /\bfresh\s+grave\b/gi, /\bunmarked\s+grave\b/gi, /\bby\s+the\s+grave\b/gi, /\bin\s+(?:his|her|the)\s+grave\b/gi, /\bopen\s+grave\b/gi],
                    signals: ['dig', 'dug', 'tomb', 'cemetery', 'graveyard', 'headstone', 'buried', 'coffin', 'dead', 'flowers', 'earth', 'dirt', 'funeral'],
                },
            ],
        },
        arms: {
            pattern: /\barms\b/gi,
            senses: [
                {
                    id: 'weapons_arms', ka: 'იარაღი', label: 'weapons', kaStems: ['იარაღ'],
                    strongPhrases: [/\bbear\s+arms\b/gi, /\bunder\s+arms\b/gi, /\blay\s+down\s+(?:their\s+)?arms\b/gi, /\btake\s+up\s+arms\b/gi, /\bseized?\s+arms\b/gi, /\bsmuggl(?:e|ed|ing)\s+arms\b/gi, /\bcache\s+of\s+arms\b/gi, /\bmen\s+at\s+arms\b/gi, /\bcall\s+to\s+arms\b/gi, /\bconceal(?:ed|ing)?\s+arms\b/gi, /\bhiding\s+arms\b/gi],
                    signals: ['weapon', 'weapons', 'sword', 'rifle', 'musket', 'cannon', 'pistol', 'guard', 'guards', 'soldier', 'soldiers', 'militia', 'arsenal', 'war', 'antiwar', 'army', 'ammunition', 'treason', 'rebellion', 'court', 'smuggling', 'smuggled'],
                },
                {
                    id: 'body_arms', ka: 'მკლავები/ხელები', label: 'limbs', kaStems: ['მკლავ', 'ხელებ'],
                    strongPhrases: [/\bin\s+(?:his|her|my|their)\s+arms\b/gi, /\bfolded\s+(?:his|her)\s+arms\b/gi, /\bcrossed\s+(?:his|her)\s+arms\b/gi, /\bopen\s+arms\b/gi, /\bwrapped\s+(?:his|her)\s+arms\b/gi],
                    signals: ['folded', 'crossed', 'embraced', 'embrace', 'shoulders', 'elbows', 'sleeves', 'hug', 'cradled', 'lifted', 'held'],
                },
            ],
        },
        spirit: {
            pattern: /\bspirits?\b/gi,
            senses: [
                {
                    id: 'soul_spirit', ka: 'სული', label: 'soul', kaStems: ['სულ'],
                    strongPhrases: [/\bhuman\s+spirit\b/gi, /\bholy\s+spirit\b/gi, /\bunbroken\s+spirit\b/gi, /\bin\s+spirit\b/gi, /\bkindred\s+spirit\b/gi],
                    signals: ['soul', 'ghost', 'eternal', 'holy', 'inner', 'spiritual', 'courage', 'heart', 'ancestor', 'prayer', 'haunt', 'faith', 'brotherhood'],
                },
                {
                    id: 'liquor_spirit', ka: 'ალკოჰოლი/სასმელი', label: 'liquor', kaStems: ['ალკოჰოლ', 'სპირტ', 'სასმელ'],
                    strongPhrases: [/\bstrong\s+spirits\b/gi, /\bdistilled\s+spirits\b/gi, /\bbottle\s+of\s+spirits\b/gi],
                    signals: ['bottle', 'drink', 'poured', 'glass', 'rum', 'brandy', 'whisky', 'tavern', 'cask', 'barrel', 'distilled'],
                },
                {
                    id: 'mood_spirit', ka: 'განწყობა', label: 'mood', kaStems: ['განწყობ', 'ხასიათ'],
                    strongPhrases: [/\bhigh\s+spirits\b/gi, /\blow\s+spirits\b/gi, /\bgood\s+spirits\b/gi],
                    signals: ['cheer', 'morale', 'lively', 'mood', 'cheerful'],
                },
            ],
        },
        figure: {
            pattern: /\bfigures?\b/gi,
            senses: [
                {
                    id: 'person_figure', ka: 'ფიგურა/სილუეტი', label: 'silhouette', kaStems: ['ფიგურ', 'სილუეტ', 'პიროვნებ'],
                    strongPhrases: [/\bdark\s+figure\b/gi, /\btall\s+figure\b/gi, /\bhooded\s+figure\b/gi, /\bcloaked\s+figure\b/gi, /\bshadowy\s+figure\b/gi, /\bpublic\s+figure\b/gi, /\bcentral\s+figure\b/gi, /\bkey\s+figure\b/gi, /\bleading\s+figure\b/gi, /\bhistorical\s+figure\b/gi, /\bliterary\s+figure\b/gi, /\bheroic\s+figure\b/gi, /\btragic\s+figure\b/gi, /\bhuman\s+figure\b/gi, /\btwo\s+figures\b/gi],
                    signals: ['shadow', 'hooded', 'cloaked', 'doorway', 'fog', 'mist', 'stood', 'emerged', 'slender', 'silhouette', 'cloak', 'lantern', 'sculpture', 'statue', 'story', 'novel', 'character', 'hero', 'protagonist', 'portrayed'],
                },
                {
                    id: 'number_figure', ka: 'რიცხვი', label: 'number', kaStems: ['რიცხვ', 'მაჩვენებელ', 'ციფრ'],
                    strongPhrases: [/\bexact\s+figures?\b/gi, /\bsales\s+figures?\b/gi, /\btotal\s+figures?\b/gi, /\brevenue\s+figures?\b/gi, /\bquarterly\s+figures?\b/gi, /\bfinancial\s+figures?\b/gi, /\bannual\s+figures?\b/gi, /\boutput\s+figures?\b/gi],
                    signals: ['sum', 'total', 'ledger', 'percent', 'percentage', 'profit', 'cost', 'million', 'billion', 'thousand', 'calculate', 'account', 'statistics', 'data', 'budget', 'revenue', 'margin', 'equity', 'shares', 'capital', 'valuation', 'quarterly', 'earnings', 'fiscal', 'finance', 'financial', 'growth', 'investor', 'market'],
                },
            ],
        },
        party: {
            pattern: /\bpart(?:y|ies)\b/gi,
            senses: [
                {
                    id: 'traveling_group', ka: 'ჯგუფი/მოგზაურთა ჯგუფი', label: 'group', kaStems: ['ჯგუფ', 'რაზმ'],
                    strongPhrases: [/\baccompan(?:y|ies|ied|ying)\s+the\s+party\b/gi, /\bone\s+of\s+the\s+party\b/gi, /\bmembers?\s+of\s+the\s+party\b/gi, /\bsearch\s+party\b/gi, /\bhunting\s+party\b/gi, /\blanding\s+party\b/gi, /\brescue\s+party\b/gi, /\barmed\s+party\b/gi, /\bled\s+the\s+party\b/gi, /\btravel(?:l)?ing\s+party\b/gi, /\bexpedition\s+party\b/gi, /\bthe\s+party\s+(?:set\s+out|wandered|reached|marched|traveled|travelled)\b/gi],
                    signals: ['journey', 'wandering', 'travelers', 'travellers', 'servant', 'expedition', 'pilgrim', 'pilgrims', 'order', 'sponsored', 'search', 'scout', 'trail', 'patrol', 'armed', 'guards', 'camp', 'lanterns', 'narrator', 'leo'],
                },
                {
                    id: 'political_party', ka: 'პარტია', label: 'political', kaStems: ['პარტი'],
                    strongPhrases: [/\bpolitical\s+party\b/gi, /\bparty\s+leader\b/gi, /\bopposition\s+party\b/gi, /\bruling\s+party\b/gi, /\bparty\s+platform\b/gi],
                    signals: ['election', 'elections', 'vote', 'voting', 'ballot', 'parliament', 'political', 'senator', 'manifesto', 'coalition', 'opposition', 'committee', 'candidate'],
                },
                {
                    id: 'legal_party', ka: 'მხარე', label: 'legal', kaStems: ['მხარ'],
                    strongPhrases: [/\bthird\s+party\b/gi, /\bcontracting\s+part(?:y|ies)\b/gi, /\binterested\s+part(?:y|ies)\b/gi, /\baggrieved\s+party\b/gi, /\bpart(?:y|ies)\s+to\s+the\s+(?:contract|agreement|dispute|lawsuit|treaty|case)\b/gi],
                    signals: ['contract', 'agreement', 'treaty', 'clause', 'plaintiff', 'defendant', 'dispute', 'litigation', 'counsel', 'statute', 'court', 'binding'],
                },
                {
                    id: 'social_party', ka: 'წვეულება', label: 'celebration', kaStems: ['წვეულებ'],
                    strongPhrases: [/\bdinner\s+party\b/gi, /\bbirthday\s+party\b/gi, /\bgarden\s+party\b/gi, /\bcocktail\s+party\b/gi, /\bwedding\s+party\b/gi, /\bhouse\s+party\b/gi, /\bthrow\s+a\s+party\b/gi],
                    signals: ['guests', 'music', 'dance', 'wine', 'champagne', 'banquet', 'invited', 'host', 'celebration', 'festive', 'cake', 'toast'],
                },
            ],
        },
        cell: {
            pattern: /\bcells?\b/gi,
            senses: [
                {
                    id: 'prison_cell', ka: 'საკანი', label: 'prison', kaStems: ['საკან', 'საკნ'],
                    strongPhrases: [/\bprison\s+cell\b/gi, /\bstone\s+cell\b/gi, /\bdamp\s+cell\b/gi, /\bcell\s+door\b/gi, /\bcell\s+bars?\b/gi, /\bholding\s+cell\b/gi, /\bin\s+(?:his|her|the)\s+cell\b/gi],
                    signals: ['prison', 'iron', 'bar', 'bars', 'lock', 'key', 'jailer', 'warden', 'stone', 'damp', 'prisoner', 'chain', 'sentence', 'court', 'dungeon', 'guard', 'guards', 'corridor', 'bench', 'magistrate', 'charge'],
                },
                {
                    id: 'bio_cell', ka: 'უჯრედი', label: 'biology', kaStems: ['უჯრედ'],
                    strongPhrases: [/\bblood\s+cells?\b/gi, /\bliving\s+cells?\b/gi, /\bcell\s+membrane\b/gi, /\bstem\s+cells?\b/gi, /\bcancer\s+cells?\b/gi, /\btumor\s+cells?\b/gi, /\bimmune\s+cells?\b/gi, /\bwhite\s+blood\s+cells?\b/gi, /\bred\s+blood\s+cells?\b/gi, /\b[tb]-cells?\b/gi, /\bcell\s+(?:wall|division|culture|cultures|count|line|lines|death|growth|nucleus)\b/gi],
                    signals: ['microscope', 'tissue', 'blood', 'biology', 'biological', 'organism', 'nucleus', 'membrane', 'dna', 'rna', 'genome', 'protein', 'lab', 'laboratory', 'divide', 'patient', 'patients', 'clinic', 'clinical', 'hospital', 'doctor', 'physician', 'surgeon', 'medical', 'medicine', 'virus', 'viral', 'bacteria', 'bacterial', 'pathogen', 'immune', 'tumor', 'cancer', 'biopsy', 'pathology', 'vaccine', 'culture', 'cultures', 'strain', 'strains', 'organ', 'specimen', 'vessel', 'vessels'],
                },
            ],
        },
        plant: {
            pattern: /\bplants?\b/gi,
            senses: [
                {
                    id: 'factory_plant', ka: 'ქარხანა', label: 'factory', kaStems: ['ქარხან', 'ქარხნ'],
                    strongPhrases: [/\bpower\s+plants?\b/gi, /\bsteel\s+plants?\b/gi, /\bindustrial\s+plants?\b/gi, /\bmanufacturing\s+plants?\b/gi, /\bnuclear\s+plants?\b/gi, /\bassembly\s+plants?\b/gi, /\bchemical\s+plants?\b/gi, /\bchip\s+plants?\b/gi, /\bsemiconductor\s+plants?\b/gi],
                    signals: ['factory', 'steel', 'power', 'industrial', 'worker', 'workers', 'machinery', 'chimney', 'coal', 'assembly', 'production', 'turbine', 'manufacturing', 'semiconductor', 'fabrication', 'chip', 'facility', 'capacity', 'output', 'supply', 'capital', 'revenue', 'margin', 'equity', 'shares', 'quarterly', 'operating', 'finance', 'financial'],
                },
                {
                    id: 'botanical_plant', ka: 'მცენარე', label: 'botany', kaStems: ['მცენარ'],
                    strongPhrases: [/\bpotted\s+plant\b/gi, /\bmedicinal\s+plant\b/gi],
                    signals: ['leaf', 'leaves', 'root', 'roots', 'soil', 'pot', 'flower', 'green', 'garden', 'seed', 'stem', 'herb', 'greenhouse', 'sunlight'],
                },
            ],
        },
        suit: {
            pattern: /\bsuits?\b/gi,
            senses: [
                {
                    id: 'lawsuit', ka: 'სარჩელი', label: 'legal', kaStems: ['სარჩელ'],
                    strongPhrases: [/\bfile(?:d)?\s+suit\b/gi, /\bbring\s+suit\b/gi, /\bcivil\s+suit\b/gi, /\blegal\s+suit\b/gi],
                    signals: ['court', 'judge', 'lawyer', 'plaintiff', 'damages', 'claim', 'civil', 'law'],
                },
                {
                    id: 'garment_suit', ka: 'კოსტიუმი', label: 'clothing', kaStems: ['კოსტიუმ'],
                    strongPhrases: [/\bwool\s+suit\b/gi, /\bdark\s+suit\b/gi, /\bgrey\s+suit\b/gi, /\bgray\s+suit\b/gi, /\bblack\s+suit\b/gi, /\bwearing\s+a\s+suit\b/gi],
                    signals: ['wool', 'tailor', 'jacket', 'tie', 'coat', 'wore', 'wearing', 'button', 'sleeve', 'linen', 'pocket', 'lapel'],
                },
            ],
        },
        capital: {
            pattern: /\bcapitals?\b/gi,
            senses: [
                {
                    id: 'financial_capital', ka: 'კაპიტალი', label: 'finance', kaStems: ['კაპიტალ'],
                    strongPhrases: [/\bventure\s+capital\b/gi, /\bworking\s+capital\b/gi, /\braise\s+capital\b/gi, /\bcapital\s+(?:markets?|expenditure|allocation|investment|gains?|flows?|reserves?)\b/gi, /\bseed\s+capital\b/gi, /\bhuman\s+capital\b/gi],
                    signals: ['investment', 'investor', 'investors', 'venture', 'market', 'bank', 'profit', 'asset', 'assets', 'fund', 'funds', 'economy', 'labor', 'return', 'debt', 'equity', 'wealth', 'interest', 'business', 'monopoly', 'startup', 'valuation', 'margin', 'margins', 'shares', 'shareholder', 'revenue', 'quarterly', 'earnings', 'fiscal', 'dividend', 'portfolio', 'stock', 'stocks', 'funding', 'liquidity', 'tech', 'software', 'figure', 'figures', 'finance', 'financial', 'plant'],
                },
                {
                    id: 'capital_letters', ka: 'მთავრული ასოები', label: 'letters', kaStems: ['მთავრულ', 'ასო'],
                    strongPhrases: [/\b(?:in|firm|bold|all|tall|neat|carved|engraved|printed)\s+capitals\b/gi, /\bcapital\s+letters?\b/gi, /\bprinted\s+in\s+capitals\b/gi],
                    signals: ['engraved', 'plaque', 'letters', 'carved', 'inscription', 'bold', 'firm', 'brass', 'nameplate', 'printed', 'spelled', 'sign'],
                },
                {
                    id: 'capital_city', ka: 'დედაქალაქი', label: 'city', kaStems: ['დედაქალაქ'],
                    strongPhrases: [/\bthe\s+capital\b/gi, /\bcapital\s+city\b/gi, /\broad\s+to\s+the\s+capital\b/gi],
                    signals: ['city', 'king', 'palace', 'empire', 'parliament', 'province', 'nation', 'republic', 'embassy', 'gates', 'borders'],
                },
            ],
        },
        bar: {
            pattern: /\bbars?\b/gi,
            senses: [
                {
                    id: 'iron_bar', ka: 'გისოსი', label: 'prison_grate', kaStems: ['გისოს'],
                    strongPhrases: [/\biron\s+bars?\b/gi, /\bbehind\s+bars\b/gi, /\bcell\s+bars?\b/gi, /\bwindow\s+bars?\b/gi, /\bprison\s+bars?\b/gi, /\bsteel\s+bars?\b/gi, /\bthrough\s+the\s+bars?\b/gi, /\bgrated\s+bars?\b/gi],
                    signals: ['iron', 'cell', 'prison', 'window', 'grated', 'rust', 'cold', 'grip', 'steel', 'bolted', 'lock', 'dungeon', 'cage', 'warden', 'prisoner', 'court', 'sentence'],
                },
                {
                    id: 'tavern_bar', ka: 'ბარი/დახლი', label: 'tavern', kaStems: ['ბარ', 'დახლ'],
                    strongPhrases: [/\bat\s+the\s+bar\b/gi, /\bbehind\s+the\s+bar\b/gi, /\bbar\s+stool\b/gi],
                    signals: ['drink', 'bartender', 'stool', 'whisky', 'beer', 'ale', 'tavern', 'pub', 'glass', 'liquor', 'counter', 'patrons'],
                },
                {
                    id: 'legal_bar', ka: 'ადვოკატურა/ბარიერი', label: 'legal_barrier', kaStems: ['ადვოკატურ', 'ბარიერ'],
                    strongPhrases: [/\bcalled\s+to\s+the\s+bar\b/gi, /\bbar\s+of\s+the\s+court\b/gi, /\bsand\s*bar\b/gi],
                    signals: ['counsel', 'lawyer', 'advocate', 'sandbar'],
                },
            ],
        },
        seal: {
            pattern: /\bseals?\b/gi,
            senses: [
                {
                    id: 'wax_seal', ka: 'ბეჭედი', label: 'wax_stamp', kaStems: ['ბეჭედ', 'ბეჭდ'],
                    strongPhrases: [/\bwax\s+seal\b/gi, /\bred\s+seal\b/gi, /\bbroke\s+the\s+seal\b/gi, /\bbroken\s+seal\b/gi, /\bofficial\s+seal\b/gi, /\bsignet\s+seal\b/gi, /\bseal\s+of\s+the\b/gi, /\bunder\s+seal\b/gi],
                    signals: ['wax', 'stamp', 'ring', 'signet', 'letter', 'envelope', 'document', 'parchment', 'ribbon', 'decree', 'crest', 'order', 'emblem', 'brass', 'crimson', 'stamped', 'ink', 'scroll'],
                },
                {
                    id: 'animal_seal', ka: 'სელაპი', label: 'animal', kaStems: ['სელაპ'],
                    strongPhrases: [/\bharbor\s+seal\b/gi, /\bgrey\s+seal\b/gi, /\bseal\s+pup\b/gi],
                    signals: ['ice', 'arctic', 'ocean', 'flipper', 'bark', 'fur', 'swim', 'fish', 'beach'],
                },
            ],
        },
        current: {
            pattern: /\bcurrents?\b/gi,
            senses: [
                {
                    id: 'water_current', ka: 'დინება', label: 'river_flow', kaStems: ['დინებ'],
                    strongPhrases: [/\briver\s+current\b/gi, /\bstrong\s+current\b/gi, /\bswift\s+current\b/gi, /\bdark\s+current\b/gi, /\bagainst\s+the\s+current\b/gi, /\bwith\s+the\s+current\b/gi],
                    signals: ['river', 'water', 'tide', 'stream', 'barge', 'boat', 'vessel', 'bank', 'pull', 'swept', 'drift', 'downstream', 'upstream', 'swift', 'oar', 'channel', 'shore', 'bridge'],
                },
                {
                    id: 'electric_current', ka: 'დენი', label: 'electric', kaStems: ['დენ'],
                    strongPhrases: [/\belectric\s+current\b/gi, /\bdirect\s+current\b/gi],
                    signals: ['wire', 'volt', 'spark', 'electric', 'circuit', 'battery', 'copper'],
                },
                {
                    id: 'present_current', ka: 'მიმდინარე', label: 'present', kaStems: ['მიმდინარ'],
                    strongPhrases: [/\bcurrent\s+(?:year|month|state|affairs|policy|situation|crisis|edition|market)\b/gi],
                    signals: ['policy', 'situation', 'crisis', 'edition', 'government', 'trend', 'market'],
                },
            ],
        },
        draft: {
            pattern: /\bdrafts?\b|\bdraughts?\b/gi,
            senses: [
                {
                    id: 'air_draft', ka: 'ორპირი', label: 'air_current', kaStems: ['ორპირ', 'ქარ'],
                    strongPhrases: [/\bcold\s+draft\b/gi, /\bcold\s+draught\b/gi, /\bchilly\s+draft\b/gi, /\bfrom\s+the\s+draft\b/gi, /\bin\s+the\s+draft\b/gi],
                    signals: ['cold', 'wind', 'door', 'window', 'chill', 'chimney', 'candle', 'flicker', 'corridor', 'cellar', 'shiver', 'stone', 'blew'],
                },
                {
                    id: 'manuscript_draft', ka: 'მონახაზი', label: 'manuscript', kaStems: ['მონახაზ', 'შავი პირ'],
                    strongPhrases: [/\bfirst\s+draft\b/gi, /\brough\s+draft\b/gi, /\bfinal\s+draft\b/gi],
                    signals: ['manuscript', 'letter', 'essay', 'paper', 'wrote', 'revise', 'revision', 'ink', 'treaty', 'speech', 'text', 'chapter'],
                },
            ],
        },
        mine: {
            pattern: /\bmines?\b/gi,
            senses: [
                {
                    id: 'excavation_mine', ka: 'მაღარო', label: 'shaft', kaStems: ['მაღარო'],
                    strongPhrases: [/\bcoal\s+mine\b/gi, /\bgold\s+mine\b/gi, /\bsalt\s+mine\b/gi, /\bmine\s+shaft\b/gi, /\bsilver\s+mine\b/gi],
                    signals: ['coal', 'gold', 'silver', 'shaft', 'tunnel', 'miner', 'ore', 'underground', 'pickaxe', 'pit', 'quarry', 'seam', 'cart'],
                },
                {
                    id: 'explosive_mine', ka: 'ნაღმი', label: 'explosive', kaStems: ['ნაღმ'],
                    strongPhrases: [/\bland\s*mine\b/gi, /\bsea\s+mine\b/gi, /\bmine\s*field\b/gi],
                    signals: ['explode', 'blast', 'naval', 'trench', 'soldier', 'bomb', 'shell', 'trigger', 'detonated', 'war'],
                },
            ],
        },
        chest: {
            pattern: /\bchests?\b/gi,
            senses: [
                {
                    id: 'box_chest', ka: 'სკივრი', label: 'trunk', kaStems: ['სკივრ', 'ზანდუკ'],
                    strongPhrases: [/\biron-?bound\s+chest\b/gi, /\bwooden\s+chest\b/gi, /\boak\s+chest\b/gi, /\btreasure\s+chest\b/gi, /\bheavy\s+chest\b/gi, /\blocked\s+chest\b/gi, /\bopened\s+the\s+chest\b/gi, /\bsea\s+chest\b/gi, /\bchest\s+lid\b/gi],
                    signals: ['ironbound', 'iron-bound', 'wooden', 'oak', 'lock', 'key', 'lid', 'treasure', 'coins', 'documents', 'brass', 'cellar', 'attic', 'trunk', 'clasp', 'hinges', 'cedar'],
                },
                {
                    id: 'body_chest', ka: 'მკერდი', label: 'thorax', kaStems: ['მკერდ', 'გულმკერდ'],
                    strongPhrases: [/\bhis\s+chest\b/gi, /\bher\s+chest\b/gi, /\bmy\s+chest\b/gi, /\bin\s+(?:his|her|my)\s+chest\b/gi, /\bagainst\s+(?:his|her|my)\s+chest\b/gi],
                    signals: ['breath', 'heart', 'lungs', 'ribs', 'shirt', 'coat', 'pounding', 'heaved', 'pain', 'broad', 'bare', 'throat', 'breathing'],
                },
            ],
        },
        scale: {
            pattern: /\bscales?\b/gi,
            senses: [
                {
                    id: 'balance_scale', ka: 'სასწორი', label: 'balance', kaStems: ['სასწორ'],
                    strongPhrases: [/\bweighing\s+scales?\b/gi, /\bbrass\s+scales?\b/gi, /\btip\s+the\s+scales?\b/gi, /\bscales?\s+of\s+justice\b/gi, /\bbalance\s+beam\b/gi],
                    signals: ['weigh', 'weight', 'counterweight', 'gold', 'coin', 'gram', 'pan', 'justice', 'brass'],
                },
                {
                    id: 'magnitude_scale', ka: 'მასშტაბი', label: 'magnitude', kaStems: ['მასშტაბ'],
                    strongPhrases: [/\blarge\s+scale\b/gi, /\bgrand\s+scale\b/gi, /\bsmall\s+scale\b/gi, /\bfull\s+scale\b/gi, /\bon\s+a\s+scale\b/gi, /\b(?:commercial|industrial|global|economic|enterprise)\s+scales?\b/gi, /\b(?:at|to|reach(?:ing)?)\s+scale\b/gi, /\bscale\s+(?:up|out|of\s+production|of\s+operations)\b/gi],
                    signals: ['map', 'size', 'proportion', 'massive', 'industrial', 'global', 'commercial', 'economy', 'ratio', 'level', 'empire', 'revenue', 'margin', 'capital', 'shares', 'equity', 'growth', 'company', 'startup', 'production', 'plant', 'enterprise', 'quarterly', 'market'],
                },
            ],
        },
        bow: {
            pattern: /\bbows?\b/gi,
            senses: [
                {
                    id: 'ship_bow', ka: 'ხომალდის ცხვირი', label: 'prow', kaStems: ['ცხვირ', 'ქიმ'],
                    strongPhrases: [/\bat\s+the\s+bow\b/gi, /\bover\s+the\s+bow\b/gi, /\bship(?:'s)?\s+bow\b/gi, /\bbarge(?:'s)?\s+bow\b/gi, /\bboat(?:'s)?\s+bow\b/gi, /\bbow\s+lantern\b/gi, /\bfrom\s+bow\s+to\s+stern\b/gi, /\bthe\s+bow\s+of\s+the\b/gi],
                    signals: ['ship', 'barge', 'boat', 'vessel', 'prow', 'stern', 'deck', 'water', 'wave', 'waves', 'lantern', 'hull', 'river', 'sea', 'oar', 'oars', 'rope', 'harbor', 'harbour', 'dock', 'sail'],
                },
                {
                    id: 'archery_bow', ka: 'მშვილდი', label: 'weapon', kaStems: ['მშვილდ'],
                    strongPhrases: [/\bbow\s+and\s+arrow\b/gi, /\bdrew\s+(?:his|her|the)\s+bow\b/gi, /\blong\s*bow\b/gi, /\bcross\s*bow\b/gi],
                    signals: ['arrow', 'arrows', 'quiver', 'string', 'archer', 'hunter', 'shoot', 'yew', 'target'],
                },
                {
                    id: 'courtesy_bow', ka: 'თავის დაკვრა', label: 'gesture', kaStems: ['თავი დაუკრ', 'თავის დაკვრ'],
                    strongPhrases: [/\blow\s+bow\b/gi, /\bslight\s+bow\b/gi, /\bdeep\s+bow\b/gi, /\bmade\s+a\s+bow\b/gi, /\btook\s+a\s+bow\b/gi],
                    signals: ['waist', 'polite', 'respectfully', 'greeted', 'audience', 'stage', 'humbly'],
                },
            ],
        },
        light: {
            pattern: /\blights?\b/gi,
            senses: [
                {
                    id: 'illumination_light', ka: 'სინათლე/შუქი', label: 'illumination', kaStems: ['სინათლ', 'შუქ'],
                    strongPhrases: [/\blantern\s+light\b/gi, /\bcandle\s*light\b/gi, /\bmoon\s*light\b/gi, /\bpale\s+light\b/gi, /\bdim\s+light\b/gi, /\bbeam\s+of\s+light\b/gi, /\bin\s+the\s+light\b/gi],
                    signals: ['lamp', 'lantern', 'candle', 'sun', 'moon', 'beam', 'glow', 'shadow', 'dark', 'darkness', 'dawn', 'window', 'match', 'flame', 'torch'],
                },
                {
                    id: 'low_weight_light', ka: 'მსუბუქი', label: 'weight', kaStems: ['მსუბუქ'],
                    strongPhrases: [/\blight\s+(?:step|touch|breeze|pack|load|coat|meal|rain|weight|as\s+a\s+feather)\b/gi],
                    signals: ['weight', 'heavy', 'feather', 'breeze', 'step', 'pack', 'luggage', 'carry', 'load'],
                },
            ],
        },
        cold: {
            pattern: /\bcold\b/gi,
            senses: [
                {
                    id: 'temperature_cold', ka: 'სიცივე/ცივი', label: 'temperature', kaStems: ['სიცივ', 'ცივ'],
                    strongPhrases: [/\bcold\s+(?:water|stone|iron|wind|air|night|rain|winter|steel|bars?|mist)\b/gi, /\bin\s+the\s+cold\b/gi],
                    signals: ['winter', 'frost', 'ice', 'snow', 'wind', 'shiver', 'chill', 'stone', 'water', 'rain', 'freeze', 'night', 'damp', 'iron', 'coat'],
                },
                {
                    id: 'illness_cold', ka: 'გაციება', label: 'illness', kaStems: ['გაციებ'],
                    strongPhrases: [/\bcatch\s+a\s+cold\b/gi, /\bcaught\s+a\s+cold\b/gi, /\bbad\s+cold\b/gi, /\bcommon\s+cold\b/gi, /\bhead\s+cold\b/gi, /\bchest\s+cold\b/gi, /\bsevere\s+cold\b/gi, /\bhad\s+a\s+cold\b/gi, /\bwith\s+a\s+cold\b/gi, /\b(?:fighting|battling)\s+(?:a\s+)?(?:stubborn\s+|bad\s+|lingering\s+)?(?:winter\s+|summer\s+)?cold\b/gi, /\bstubborn\s+(?:winter\s+|summer\s+)?cold\b/gi, /\bwinter\s+cold\b/gi],
                    signals: ['cough', 'sneeze', 'fever', 'doctor', 'physician', 'nurse', 'nose', 'throat', 'medicine', 'medical', 'bed', 'patient', 'patients', 'clinic', 'clinical', 'hospital', 'symptom', 'symptoms', 'virus', 'viral', 'infection', 'respiratory', 'treatment', 'ward', 'strain', 'discharge', 'trial', 'stubborn', 'fighting', 'antiviral', 'aspirin', 'cardiology', 'coronary', 'lesion', 'benign', 'mg'],
                },
            ],
        },
        fair: {
            pattern: /\bfairs?\b/gi,
            senses: [
                {
                    id: 'just_fair', ka: 'სამართლიანი', label: 'just', kaStems: ['სამართლიან'],
                    strongPhrases: [/\bfair\s+(?:trial|hearing|deal|price|share|decision|judgment|judgement|treatment)\b/gi],
                    signals: ['trial', 'judge', 'magistrate', 'court', 'law', 'justice', 'decision', 'honest', 'equal', 'verdict'],
                },
                {
                    id: 'market_fair', ka: 'ბაზრობა', label: 'market', kaStems: ['ბაზრობ'],
                    strongPhrases: [/\bautumn\s+fair\b/gi, /\btown\s+fair\b/gi, /\bmarket\s+fair\b/gi, /\bcountry\s+fair\b/gi],
                    signals: ['market', 'tent', 'stall', 'merchant', 'music', 'crowd', 'wares', 'carnival'],
                },
            ],
        },
        match: {
            pattern: /\bmatch(?:es)?\b/gi,
            senses: [
                {
                    id: 'fire_match', ka: 'ასანთი', label: 'fire_stick', kaStems: ['ასანთ'],
                    strongPhrases: [/\bsulfur\s+match\b/gi, /\bsulphur\s+match\b/gi, /\bstruck\s+a\s+match\b/gi, /\bstrike\s+a\s+match\b/gi, /\blit\s+a\s+match\b/gi, /\bwooden\s+match\b/gi, /\bmatch\s*box\b/gi, /\bflare\s+of\s+the\s+match\b/gi, /\bmatch\s+flared\b/gi],
                    signals: ['sulfur', 'sulphur', 'struck', 'strike', 'flame', 'candle', 'lamp', 'lantern', 'tobacco', 'pipe', 'spark', 'lit', 'flicker', 'smoke', 'dark', 'darkness', 'passage', 'tunnel'],
                },
                {
                    id: 'contest_match', ka: 'შეჯიბრი/მატჩი', label: 'contest', kaStems: ['შეჯიბრ', 'მატჩ'],
                    strongPhrases: [/\bboxing\s+match\b/gi, /\bchess\s+match\b/gi, /\bfootball\s+match\b/gi, /\bwon\s+the\s+match\b/gi],
                    signals: ['boxing', 'chess', 'football', 'tennis', 'tournament', 'winner', 'score', 'opponent', 'team', 'ring'],
                },
            ],
        },
        letter: {
            pattern: /\bletters?\b/gi,
            senses: [
                {
                    id: 'epistle_letter', ka: 'წერილი', label: 'epistle', kaStems: ['წერილ'],
                    strongPhrases: [/\bsealed\s+letter\b/gi, /\bwrote\s+a\s+letter\b/gi, /\bsent\s+a\s+letter\b/gi, /\bfolded\s+letter\b/gi, /\bletter\s+from\b/gi, /\bletter\s+to\b/gi],
                    signals: ['seal', 'wax', 'envelope', 'wrote', 'written', 'send', 'sent', 'post', 'courier', 'fold', 'folded', 'ink', 'paper', 'signed', 'deliver'],
                },
                {
                    id: 'alphabet_letter', ka: 'ასო', label: 'character', kaStems: ['ასო'],
                    strongPhrases: [/\bcapital\s+letters?\b/gi, /\bengraved\s+letters?\b/gi, /\bcarved\s+letters?\b/gi, /\bbrass\s+letters?\b/gi, /\bin\s+bold\s+letters?\b/gi],
                    signals: ['alphabet', 'engraved', 'carved', 'plaque', 'spelled', 'initial', 'inscription', 'font', 'chiseled'],
                },
            ],
        },
        state: {
            pattern: /\bstates?\b/gi,
            senses: [
                {
                    id: 'polity_state', ka: 'სახელმწიფო', label: 'polity', kaStems: ['სახელმწიფო'],
                    strongPhrases: [/\benemy\s+of\s+the\s+state\b/gi, /\baffairs\s+of\s+state\b/gi, /\bstate\s+prison\b/gi, /\bhead\s+of\s+state\b/gi, /\bsecurity\s+of\s+the\s+state\b/gi],
                    signals: ['law', 'government', 'crown', 'republic', 'empire', 'minister', 'treason', 'council', 'border', 'citizen', 'tax', 'authority', 'magistrate'],
                },
                {
                    id: 'condition_state', ka: 'მდგომარეობა', label: 'condition', kaStems: ['მდგომარეობ'],
                    strongPhrases: [/\bstate\s+of\s+(?:mind|shock|panic|repair|decay|grace|health|affairs)\b/gi, /\bin\s+a\s+state\s+of\b/gi],
                    signals: ['mind', 'health', 'shock', 'panic', 'repair', 'decay', 'emotional', 'nervous'],
                },
            ],
        },
        lead: {
            pattern: /\blead\b/gi,
            senses: [
                {
                    id: 'metal_lead', ka: 'ტყვია', label: 'metal', kaStems: ['ტყვი'],
                    strongPhrases: [/\bheavy\s+as\s+lead\b/gi, /\bmolten\s+lead\b/gi, /\blead\s+pipe\b/gi, /\blead\s+weight\b/gi, /\blead\s+seal\b/gi, /\blead\s+shot\b/gi],
                    signals: ['heavy', 'metal', 'bullet', 'shot', 'pipe', 'melt', 'solder', 'weight', 'sink', 'molten', 'alloy', 'pewter', 'tin', 'iron', 'brass'],
                },
                {
                    id: 'guide_lead', ka: 'წაყვანა/ხელმძღვანელობა', label: 'guide', kaStems: ['წაყვან', 'წაუძღვ', 'მიჰყავ', 'ხელმძღვანელ'],
                    strongPhrases: [/\btake\s+the\s+lead\b/gi, /\bin\s+the\s+lead\b/gi, /\blead\s+the\s+way\b/gi, /\blead\s+(?:him|her|us|them)\b/gi],
                    signals: ['path', 'way', 'corridor', 'road', 'follow', 'guide', 'leader', 'trail', 'clue', 'troops', 'escape'],
                },
            ],
        },
        case: {
            pattern: /\bcases?\b/gi,
            senses: [
                {
                    id: 'legal_case', ka: 'საქმე', label: 'legal', kaStems: ['საქმ'],
                    strongPhrases: [/\bthe\s+case\s+against\b/gi, /\bcourt\s+case\b/gi, /\blegal\s+case\b/gi],
                    signals: ['court', 'judge', 'magistrate', 'trial', 'lawyer', 'witness', 'evidence', 'charge', 'verdict', 'prosecutor'],
                },
                {
                    id: 'enclosure_case', ka: 'ბუდე/ფუტლარი', label: 'casing', kaStems: ['ბუდ', 'ფუტლარ', 'კორპუს'],
                    strongPhrases: [/\b(?:watch|brass|silver|clock|wooden|glass|grandfather\s+clock)\s+cases?\b/gi, /\bhollowed\s+(?:[a-z]+\s+){0,2}cases?\b/gi],
                    signals: ['watch', 'clock', 'grandfather', 'hollowed', 'brass', 'silver', 'lid', 'hinged', 'engraved', 'pocket', 'spring', 'dial', 'clockmaker', 'wooden', 'oak', 'walnut', 'mahogany'],
                },
            ],
        },
        culture: {
            pattern: /\bcultures?\b/gi,
            senses: [
                {
                    id: 'bio_culture', ka: 'კულტურა', label: 'microbiology', kaStems: ['კულტურ'],
                    strongPhrases: [/\bbacterial\s+cultures?\b/gi, /\bcell\s+cultures?\b/gi, /\btissue\s+cultures?\b/gi, /\bblood\s+cultures?\b/gi, /\blab(?:oratory)?\s+cultures?\b/gi, /\bthroat\s+cultures?\b/gi, /\bpetri\s+dish\b/gi, /\bincubat(?:ed|ing)\s+(?:the\s+)?cultures?\b/gi],
                    signals: ['bacteria', 'bacterial', 'microscope', 'petri', 'agar', 'lab', 'laboratory', 'specimen', 'sample', 'strain', 'strains', 'pathogen', 'cell', 'cells', 'incubate', 'colony', 'clinical', 'hospital', 'antibiotic', 'swab', 'assay', 'patient', 'medical', 'medicine', 'virus', 'biology', 'biological'],
                },
                {
                    id: 'societal_culture', ka: 'კულტურა/ტრადიცია', label: 'society', kaStems: ['კულტურ', 'ტრადიცი'],
                    strongPhrases: [/\bpopular\s+culture\b/gi, /\bwestern\s+culture\b/gi, /\bnational\s+culture\b/gi, /\bancient\s+culture\b/gi, /\bliterary\s+culture\b/gi, /\bcorporate\s+culture\b/gi],
                    signals: ['art', 'music', 'literature', 'tradition', 'society', 'history', 'language', 'heritage', 'festival', 'customs', 'civilization'],
                },
            ],
        },
        strain: {
            pattern: /\bstrains?\b/gi,
            senses: [
                {
                    id: 'bio_strain', ka: 'შტამი', label: 'microbiology', kaStems: ['შტამ'],
                    strongPhrases: [/\bviral\s+strains?\b/gi, /\bbacterial\s+strains?\b/gi, /\bmutant\s+strains?\b/gi, /\bresistant\s+strains?\b/gi, /\bnew\s+strains?\b/gi, /\bflu\s+strains?\b/gi, /\bpathogen\s+strains?\b/gi, /\bisolated\s+(?:a|the)\s+strain\b/gi],
                    signals: ['virus', 'viral', 'bacteria', 'bacterial', 'pathogen', 'vaccine', 'antibiotic', 'resistant', 'mutation', 'genome', 'culture', 'cultures', 'patient', 'patients', 'infection', 'epidemic', 'outbreak', 'lab', 'laboratory', 'clinical', 'cell', 'cells', 'hospital', 'doctor', 'physician', 'medical', 'medicine', 'biology'],
                },
                {
                    id: 'physical_strain', ka: 'დაძაბვა/დატვირთვა', label: 'tension', kaStems: ['დაძაბვ', 'დატვირთვ', 'დაჭიმვ'],
                    strongPhrases: [/\bunder\s+(?:great\s+|heavy\s+)?strain\b/gi, /\bmuscle\s+strain\b/gi, /\bmental\s+strain\b/gi, /\bfinancial\s+strain\b/gi, /\bstrain\s+on\b/gi],
                    signals: ['rope', 'cable', 'bridge', 'weight', 'pressure', 'stress', 'nerves', 'fatigue', 'heavy', 'tension', 'pull'],
                },
            ],
        },
        discharge: {
            pattern: /\bdischarg(?:e|ed|es|ing)\b/gi,
            senses: [
                {
                    id: 'medical_discharge', ka: 'გაწერა', label: 'hospital_release', kaStems: ['გაწერ'],
                    strongPhrases: [/\bdischarg(?:ed|ing)\s+(?:from|the\s+patient)\b/gi, /\bhospital\s+discharge\b/gi, /\bdischarge\s+(?:summary|papers|notes|date)\b/gi, /\bpatient\s+(?:was\s+)?discharged\b/gi, /\bready\s+for\s+discharge\b/gi, /\bafter\s+discharge\b/gi],
                    signals: ['patient', 'patients', 'hospital', 'ward', 'clinic', 'clinical', 'doctor', 'physician', 'nurse', 'recovery', 'recovered', 'admitted', 'treatment', 'medication', 'stable', 'condition', 'medical', 'medicine', 'trial', 'fever'],
                },
                {
                    id: 'energy_or_weapon_discharge', ka: 'განმუხტვა/გასროლა', label: 'release', kaStems: ['განმუხტვ', 'გასროლ'],
                    strongPhrases: [/\belectric(?:al)?\s+discharge\b/gi, /\bstatic\s+discharge\b/gi, /\baccidental\s+discharge\b/gi, /\bdischarge\s+(?:a|the)\s+(?:weapon|rifle|gun|pistol)\b/gi],
                    signals: ['voltage', 'spark', 'electric', 'capacitor', 'battery', 'rifle', 'gun', 'pistol', 'weapon', 'bullet', 'trigger', 'cannon'],
                },
            ],
        },
        trial: {
            pattern: /\btrials?\b/gi,
            senses: [
                {
                    id: 'clinical_trial', ka: 'კლინიკური კვლევა', label: 'clinical', kaStems: ['კლინიკურ', 'კვლევ', 'ცდ'],
                    strongPhrases: [/\bclinical\s+trials?\b/gi, /\bphase\s+(?:i|ii|iii|1|2|3)\s+trials?\b/gi, /\bdouble-?blind\s+trials?\b/gi, /\bplacebo-?controlled\s+trials?\b/gi, /\bdrug\s+trials?\b/gi, /\bvaccine\s+trials?\b/gi, /\bhuman\s+trials?\b/gi],
                    signals: ['patient', 'patients', 'placebo', 'drug', 'vaccine', 'dosage', 'dose', 'therapy', 'treatment', 'efficacy', 'hospital', 'clinic', 'clinical', 'doctor', 'physician', 'cohort', 'medical', 'medicine', 'protocol', 'biopsy', 'blood', 'cell', 'cells', 'strain', 'culture', 'discharge'],
                },
                {
                    id: 'legal_trial', ka: 'სასამართლო პროცესი', label: 'law', kaStems: ['სასამართლო', 'პროცეს'],
                    strongPhrases: [/\bstand\s+trial\b/gi, /\bon\s+trial\b/gi, /\bfair\s+trial\b/gi, /\bcriminal\s+trial\b/gi, /\bpublic\s+trial\b/gi, /\bput\s+on\s+trial\b/gi, /\btrial\s+by\s+jury\b/gi],
                    signals: ['judge', 'magistrate', 'court', 'courtroom', 'jury', 'verdict', 'sentence', 'charge', 'charges', 'prosecutor', 'defendant', 'witness', 'lawyer', 'guilty', 'innocent', 'prison', 'indictment', 'bailiff'],
                },
            ],
        },
        subject: {
            pattern: /\bsubjects?\b/gi,
            senses: [
                {
                    id: 'royal_subject', ka: 'ქვეშევრდომი', label: 'vassal', kaStems: ['ქვეშევრდომ'],
                    strongPhrases: [/\bloyal\s+subjects?\b/gi, /\broyal\s+subjects?\b/gi, /\bking(?:'s)?\s+subjects?\b/gi, /\bcrown(?:'s)?\s+subjects?\b/gi, /\bemperor(?:'s)?\s+subjects?\b/gi, /\b(?:his|her)\s+majesty(?:'s)?\s+subjects?\b/gi, /\bsubjects?\s+of\s+the\s+(?:crown|king|queen|realm|empire|throne)\b/gi],
                    signals: ['king', 'queen', 'monarch', 'emperor', 'empress', 'throne', 'crown', 'palace', 'realm', 'kingdom', 'empire', 'noble', 'nobles', 'nobility', 'lord', 'duke', 'count', 'baron', 'courtier', 'courtiers', 'allegiance', 'fealty', 'sovereign', 'tribute', 'decree', 'edict', 'royal', 'imperial', 'diplomatic', 'treaty', 'ambassador', 'envoy', 'chancellor', 'estate', 'estates'],
                },
                {
                    id: 'topic_subject', ka: 'თემა/საგანი', label: 'topic', kaStems: ['თემ', 'საგან', 'საგნ'],
                    strongPhrases: [/\bchange(?:d)?\s+the\s+subject\b/gi, /\bon\s+the\s+subject\s+of\b/gi, /\bsubject\s+matter\b/gi, /\bschool\s+subjects?\b/gi],
                    signals: ['topic', 'discussion', 'essay', 'lecture', 'book', 'conversation', 'study', 'research', 'science', 'mathematics', 'debate'],
                },
            ],
        },
        estate: {
            pattern: /\bestates?\b/gi,
            senses: [
                {
                    id: 'historical_estate', ka: 'წოდება/მამული', label: 'nobility_manor', kaStems: ['წოდებ', 'მამულ', 'ადგილ-მამულ'],
                    strongPhrases: [/\bcountry\s+estates?\b/gi, /\bfamily\s+estates?\b/gi, /\broyal\s+estates?\b/gi, /\bnoble\s+estates?\b/gi, /\bthird\s+estate\b/gi, /\bfourth\s+estate\b/gi, /\bestates?\s+general\b/gi, /\bthree\s+estates\b/gi, /\bhereditary\s+estates?\b/gi, /\bancestral\s+estates?\b/gi, /\bmerchant\s+estate\b/gi, /\bfeudal\s+estate\b/gi],
                    signals: ['king', 'queen', 'noble', 'nobles', 'nobility', 'aristocracy', 'clergy', 'duke', 'duchess', 'count', 'baron', 'lord', 'manor', 'palace', 'crown', 'realm', 'feudal', 'vassal', 'chancellor', 'diplomat', 'diplomatic', 'ambassador', 'envoy', 'treaty', 'courtier', 'courtiers', 'heir', 'inheritance', 'royal', 'imperial', 'monarch', 'emperor', 'subject', 'subjects', 'throne', 'chateau', 'shah', 'vizier', 'tribute', 'provincial', 'sovereign', 'decree', 'dynasty', 'monastic', 'archive', 'dispatch'],
                },
                {
                    id: 'real_estate_property', ka: 'უძრავი ქონება', label: 'property', kaStems: ['უძრავ', 'ქონებ'],
                    strongPhrases: [/\breal\s+estate\b/gi, /\bestate\s+agent\b/gi, /\bestate\s+tax\b/gi],
                    signals: ['mortgage', 'broker', 'market', 'commercial', 'residential', 'housing', 'property', 'investment', 'developer'],
                },
            ],
        },
        count: {
            pattern: /\bcounts?\b/gi,
            senses: [
                {
                    id: 'noble_count', ka: 'გრაფი', label: 'nobility', kaStems: ['გრაფ'], titleCaseBonus: 7, requireTitleCase: true,
                    strongPhrases: [/\bCount\s+[A-Z][a-z]+\b/g, /\bthe\s+Count\b/g, /\bCount(?:'s|s')\b/g, /\bCount\s+of\b/gi],
                    signals: ['king', 'queen', 'palace', 'throne', 'court', 'courtier', 'courtiers', 'duke', 'duchess', 'baron', 'lord', 'lady', 'noble', 'nobles', 'nobility', 'ambassador', 'envoy', 'diplomat', 'diplomatic', 'treaty', 'chancellor', 'emperor', 'realm', 'estate', 'estates', 'royal', 'imperial', 'subject', 'subjects'],
                },
                {
                    id: 'legal_count', ka: 'ბრალდების პუნქტი', label: 'indictment_point', kaStems: ['ბრალდებ', 'პუნქტ', 'მუხლ'],
                    strongPhrases: [/\b(?:first|second|third|fourth|fifth|final|each|every|single|multiple|two|three|four|five|\d+)\s+counts?\s+(?:of|against)\b/gi, /\b(?:first|second|third|fourth|fifth)\s+count\b/gi, /\bcounts?\s+of\s+(?:treason|murder|fraud|theft|conspiracy|perjury|embezzlement|bribery|espionage|assault|forgery)\b/gi, /\b(?:not\s+)?guilty\s+on\s+(?:all|every|the\s+\w+)\s+counts?\b/gi, /\bindicted\s+on\s+\w+\s+counts?\b/gi],
                    signals: ['court', 'courtroom', 'judge', 'magistrate', 'jury', 'trial', 'verdict', 'indictment', 'prosecutor', 'defendant', 'charge', 'charges', 'guilty', 'acquit', 'acquitted', 'sentence', 'testimony', 'lawyer', 'counsel', 'bailiff'],
                },
                {
                    id: 'tally_count', ka: 'თვლა/რაოდენობა', label: 'tally', kaStems: ['თვლ', 'რაოდენობ', 'მაჩვენებელ'],
                    strongPhrases: [/\bblood\s+count\b/gi, /\bcell\s+count\b/gi, /\bwhite\s+blood\s+cell\s+count\b/gi, /\bword\s+count\b/gi, /\bhead\s+count\b/gi, /\blost\s+count\b/gi, /\bkeep\s+count\b/gi],
                    signals: ['total', 'number', 'tally', 'sum', 'microscope', 'blood', 'cells', 'census', 'votes'],
                },
                {
                    id: 'matter_count', ka: 'მნიშვნელობა აქვს', label: 'matter', kaStems: ['მნიშვნელობ', 'ფას'],
                    strongPhrases: [/\b(?:what|nothing|everything|else|that|really|truly)\s+counts\b/gi, /\bcounts?\s+for\s+(?:much|little|nothing|everything)\b/gi, /\bcount\s+on\b/gi],
                    signals: ['matters', 'important', 'leader', 'servant', 'society', 'character'],
                },
            ],
        },
        equity: {
            pattern: /\bequit(?:y|ies)\b/gi,
            senses: [
                {
                    id: 'financial_equity', ka: 'კაპიტალი/წილი', label: 'finance', kaStems: ['კაპიტალ', 'წილ', 'აქცი'],
                    strongPhrases: [/\bprivate\s+equity\b/gi, /\breturn\s+on\s+equity\b/gi, /\bhome\s+equity\b/gi, /\bshareholders?(?:'|’)?\s+equity\b/gi, /\bequity\s+(?:stake|market|markets|fund|funds|capital|financing|value|valuation|investors?|holders?|grants?|options?)\b/gi],
                    signals: ['capital', 'shares', 'margin', 'margins', 'revenue', 'profit', 'investor', 'investors', 'venture', 'valuation', 'startup', 'stock', 'stocks', 'dividend', 'debt', 'bond', 'market', 'fund', 'portfolio', 'balance', 'earnings', 'quarter', 'quarterly', 'fiscal', 'finance', 'financial', 'company', 'corporate', 'ipo', 'figure', 'figures', 'plant', 'tech', 'software'],
                },
                {
                    id: 'fairness_equity', ka: 'სამართლიანობა', label: 'fairness', kaStems: ['სამართლიანობ', 'თანასწორობ'],
                    strongPhrases: [/\bsocial\s+equity\b/gi, /\bhealth\s+equity\b/gi, /\beducational\s+equity\b/gi, /\bequity\s+and\s+inclusion\b/gi, /\bcourt\s+of\s+equity\b/gi],
                    signals: ['fairness', 'justice', 'equality', 'inclusion', 'diversity', 'rights', 'community', 'access', 'social'],
                },
            ],
        },
        shares: {
            pattern: /\bshares?\b/gi,
            senses: [
                {
                    id: 'financial_shares', ka: 'აქციები', label: 'stocks', kaStems: ['აქცი'],
                    strongPhrases: [/\bcommon\s+shares\b/gi, /\bpreferred\s+shares\b/gi, /\bcompany\s+shares\b/gi, /\bshare\s+price\b/gi, /\bmarket\s+share\b/gi, /\bearnings\s+per\s+share\b/gi, /\bissued\s+shares\b/gi, /\bbuyback\s+of\s+shares\b/gi, /\bshares?\s+(?:rose|fell|surged|dropped|plunged|rallied|traded|closed)\b/gi],
                    signals: ['stock', 'stocks', 'equity', 'capital', 'margin', 'margins', 'dividend', 'investor', 'investors', 'market', 'exchange', 'valuation', 'revenue', 'profit', 'earnings', 'quarter', 'quarterly', 'ipo', 'portfolio', 'broker', 'finance', 'financial', 'figure', 'figures', 'plant', 'tech', 'startup'],
                },
                {
                    id: 'portion_shares', ka: 'წილი/ნაწილი', label: 'portion', kaStems: ['წილ', 'ნაწილ'],
                    strongPhrases: [/\bfair\s+share\b/gi, /\blion(?:'s)?\s+share\b/gi, /\bequal\s+shares?\b/gi],
                    signals: ['divide', 'divided', 'split', 'portion', 'harvest', 'food', 'bread', 'inheritance', 'burden', 'blame'],
                },
                {
                    id: 'verb_share', ka: 'გაზიარება', label: 'verb_share', kaStems: ['გაზიარ', 'იზიარ'],
                    strongPhrases: [/\b(?:to|they|we|i|you|will|can|may|might|must|would|should|cannot|not)\s+share\b/gi, /\bprofit\s+sharing\b/gi, /\bshare\s+(?:the|a|his|her|their|our|in|with)\b/gi, /\bshares?\s+(?:the|a|his|her|their|our)\s+(?:vision|purpose|burden|belief|experience|values|responsibility|life|goal)\b/gi],
                    signals: ['community', 'vision', 'purpose', 'experience', 'values', 'responsibility', 'common', 'together'],
                },
            ],
        },
        margin: {
            pattern: /\bmargins?\b/gi,
            senses: [
                {
                    id: 'financial_margin', ka: 'მარჟა', label: 'finance', kaStems: ['მარჟ'],
                    strongPhrases: [/\bprofit\s+margins?\b/gi, /\bgross\s+margins?\b/gi, /\boperating\s+margins?\b/gi, /\bnet\s+margins?\b/gi, /\bmargin\s+(?:expansion|compression|call|debt|trading)\b/gi, /\bthin\s+margins?\b/gi, /\bwide\s+margins?\b/gi],
                    signals: ['revenue', 'profit', 'cost', 'costs', 'capital', 'equity', 'shares', 'earnings', 'quarter', 'quarterly', 'sales', 'figure', 'figures', 'percent', 'percentage', 'finance', 'financial', 'investor', 'market', 'valuation', 'pricing', 'plant', 'tech', 'software', 'startup'],
                },
                {
                    id: 'page_margin', ka: 'ველი/არშია', label: 'page_edge', kaStems: ['ველ', 'არში', 'კიდ'],
                    strongPhrases: [/\bin\s+the\s+margins?\b/gi, /\bpage\s+margins?\b/gi, /\bnotes?\s+in\s+the\s+margin\b/gi, /\bscribbled\s+in\s+the\s+margin\b/gi],
                    signals: ['page', 'book', 'manuscript', 'notebook', 'ink', 'pencil', 'handwriting', 'scribbled', 'annotation', 'text', 'paper', 'column'],
                },
            ],
        },
        withdrawal: {
            pattern: /\bwithdrawals?\b/gi,
            senses: [
                {
                    id: 'reflective_withdrawal', ka: 'განრიდება/განმარტოება', label: 'detachment', kaStems: ['განრიდებ', 'განმარტოებ', 'ჩამოშორებ'],
                    strongPhrases: [/\bart\s+of\s+withdrawal\b/gi, /\bwithdrawal\s+and\s+return\b/gi, /\bappropriate\s+withdrawal\b/gi, /\bstrategic\s+withdrawal\b/gi, /\bwithdrawal\s+—\s*finding\b/gi],
                    signals: ['pacing', 'optimum', 'reflection', 'meditation', 'leader', 'servant', 'resources', 'pressure', 'awareness', 'solitude', 'retreat', 'renewal', 'stress'],
                },
                {
                    id: 'financial_withdrawal', ka: 'თანხის გატანა', label: 'banking', kaStems: ['გატან'],
                    strongPhrases: [/\bcash\s+withdrawal\b/gi, /\bbank\s+withdrawal\b/gi, /\bwithdrawal\s+from\s+(?:the\s+)?account\b/gi],
                    signals: ['account', 'atm', 'bank', 'deposit', 'funds', 'cash', 'balance', 'teller'],
                },
            ],
        },
        scholarship: {
            pattern: /\bscholarships?\b/gi,
            senses: [
                {
                    id: 'academic_scholarship', ka: 'მეცნიერება/სამეცნიერო სამყარო', label: 'academia', kaStems: ['სამეცნიერო', 'მეცნიერებ'],
                    strongPhrases: [/\bworld\s+of\s+scholarship\b/gi, /\bmodern\s+scholarship\b/gi, /\bhistorical\s+scholarship\b/gi, /\bbiblical\s+scholarship\b/gi, /\bliterary\s+scholarship\b/gi, /\bfruit\s+of\s+scholarship\b/gi],
                    signals: ['scholar', 'scholars', 'research', 'literature', 'classic', 'academic', 'history', 'journal', 'knowledge', 'study', 'essay', 'university'],
                },
                {
                    id: 'financial_scholarship', ka: 'სტიპენდია', label: 'grant', kaStems: ['სტიპენდი'],
                    strongPhrases: [/\bwon\s+a\s+scholarship\b/gi, /\bfull\s+scholarship\b/gi, /\bathletic\s+scholarship\b/gi, /\bscholarship\s+fund\b/gi, /\bapply\s+for\s+a\s+scholarship\b/gi],
                    signals: ['tuition', 'stipend', 'grant', 'award', 'fee', 'fees', 'aid'],
                },
            ],
        },
        journal: {
            pattern: /\bjournals?\b/gi,
            senses: [
                {
                    id: 'diary_journal', ka: 'დღიური', label: 'diary', kaStems: ['დღიურ'],
                    strongPhrases: [/\bhis\s+journal\b/gi, /\bher\s+journal\b/gi, /\bmy\s+journal\b/gi, /\bkept\s+a\s+journal\b/gi, /\bpersonal\s+journal\b/gi, /\bjournal\s+entries?\b/gi],
                    signals: ['diary', 'memoir', 'classic', 'autobiography', 'wrote', 'pages', 'quaker', 'personal', 'reflections', 'notes', 'literary'],
                },
                {
                    id: 'periodical_journal', ka: 'სამეცნიერო ჟურნალი', label: 'periodical', kaStems: ['ჟურნალ'],
                    strongPhrases: [/\bmedical\s+journal\b/gi, /\bscientific\s+journal\b/gi, /\bpeer-?reviewed\s+journal\b/gi, /\bpublished\s+in\s+the\s+journal\b/gi],
                    signals: ['issue', 'volume', 'editorial', 'published', 'subscribers', 'quarterly', 'article'],
                },
            ],
        },
        pressure: {
            pattern: /\bpressures?\b/gi,
            senses: [
                {
                    id: 'social_pressure', ka: 'ზეწოლა/დაძაბულობა', label: 'stress', kaStems: ['ზეწოლ', 'დაძაბულობ'],
                    strongPhrases: [/\bendure\s+the\s+pressure\b/gi, /\bunder\s+pressure\b/gi, /\bpeer\s+pressure\b/gi, /\bsocial\s+pressure\b/gi, /\bpolitical\s+pressure\b/gi, /\bpublic\s+pressure\b/gi, /\bpressure\s+of\s+(?:events|work|leadership|time)\b/gi],
                    signals: ['leader', 'leadership', 'stress', 'tension', 'work', 'crisis', 'decision', 'responsibility', 'events', 'demand', 'demands', 'institution', 'society', 'endure', 'servant'],
                },
                {
                    id: 'physical_pressure', ka: 'წნევა', label: 'physics_medical', kaStems: ['წნევ'],
                    strongPhrases: [/\bblood\s+pressure\b/gi, /\bair\s+pressure\b/gi, /\batmospheric\s+pressure\b/gi, /\bsteam\s+pressure\b/gi, /\bpressure\s+gauge\b/gi],
                    signals: ['systolic', 'diastolic', 'mmhg', 'artery', 'valve', 'boiler', 'steam', 'barometer', 'psi', 'atmosphere'],
                },
            ],
        },
        tension: {
            pattern: /\btensions?\b/gi,
            senses: [
                {
                    id: 'psych_tension', ka: 'დაძაბულობა', label: 'psychological', kaStems: ['დაძაბულობ'],
                    strongPhrases: [/\balleviation\s+of\s+tension\b/gi, /\bsocial\s+tension\b/gi, /\bpolitical\s+tension\b/gi, /\binner\s+tension\b/gi, /\bcreative\s+tension\b/gi, /\brelease\s+tension\b/gi],
                    signals: ['stress', 'anxiety', 'conflict', 'pressure', 'relief', 'alleviation', 'emotion', 'leader', 'institution', 'community', 'society', 'servant'],
                },
                {
                    id: 'electric_tension', ka: 'ძაბვა', label: 'voltage', kaStems: ['ძაბვ'],
                    strongPhrases: [/\bhigh-?tension\s+(?:wire|line|cable|tower)\b/gi, /\belectrical\s+tension\b/gi],
                    signals: ['voltage', 'volt', 'wire', 'cable', 'transformer', 'current', 'circuit'],
                },
            ],
        },
        trustee: {
            pattern: /\btrustees?\b/gi,
            senses: [
                {
                    id: 'board_trustee', ka: 'მეურვე', label: 'steward', kaStems: ['მეურვ'],
                    strongPhrases: [/\bboard\s+of\s+trustees?\b/gi, /\btrustee\s+role\b/gi, /\btrustees?\s+as\s+servants?\b/gi, /\bseveral\s+trustees?\b/gi, /\bchairman\s+of\s+the\s+trustees?\b/gi],
                    signals: ['institution', 'institutions', 'board', 'chairman', 'governance', 'servant', 'leader', 'organization', 'university', 'hospital', 'foundation', 'stewardship', 'purpose'],
                },
                {
                    id: 'legal_fiduciary_trustee', ka: 'რწმუნებული', label: 'fiduciary', kaStems: ['რწმუნებულ', 'მეურვ'],
                    strongPhrases: [/\bbankruptcy\s+trustee\b/gi, /\bestate\s+trustee\b/gi, /\btrustee\s+in\s+bankruptcy\b/gi],
                    signals: ['bankruptcy', 'creditor', 'creditors', 'liquidation', 'probate', 'court'],
                },
            ],
        },
    };

    const DOMAIN_SIGNALS = {
        nautical_maritime: ['river', 'riverbank', 'barge', 'ship', 'vessel', 'prow', 'bow', 'harbor', 'harbour', 'dock', 'wharf', 'current', 'tide', 'sail', 'anchor', 'oars', 'captain', 'crew', 'canal', 'quay', 'pier', 'shore', 'hull', 'voyage', 'sea', 'maritime', 'ferry', 'boat', 'deck', 'moored', 'downstream'],
        legal_courtroom: ['court', 'courtroom', 'judge', 'magistrate', 'jury', 'trial', 'verdict', 'sentence', 'charge', 'charges', 'accusation', 'prison', 'cell', 'bars', 'bailiff', 'witness', 'prosecutor', 'defendant', 'indictment', 'testimony', 'arrest', 'dungeon', 'warden', 'gavel', 'custody', 'guilty', 'treason'],
        philosophical_literary: ['pilgrimage', 'brotherhood', 'order', 'speaker', 'spirit', 'soul', 'destiny', 'eternity', 'contemplation', 'chronicle', 'wisdom', 'sacred', 'monastery', 'vow', 'disciple', 'scripture', 'mystic', 'relic', 'conscience'],
        leadership_ethics_essay: ['servant', 'servant-leader', 'servant-leadership', 'leader', 'leaders', 'leadership', 'follower', 'followers', 'institution', 'institutions', 'institutional', 'trustee', 'trustees', 'stewardship', 'foresight', 'awareness', 'persuasion', 'empathy', 'legitimacy', 'conceptualize', 'conceptualizing', 'ethics', 'ethical', 'moral', 'morality', 'responsibility', 'consensus', 'mentor', 'mentoring', 'virtue', 'integrity', 'alienation', 'initiative', 'community', 'humanity', 'society', 'democracy', 'entheos', 'serving', 'serve', 'trust', 'listening', 'philosophy', 'philosophical', 'essay', 'vision', 'purpose', 'humility', 'service'],
        satirical_scifi: ['spaceship', 'spacecraft', 'starship', 'planet', 'martian', 'galaxy', 'orbit', 'teleport', 'rocket', 'colony', 'alien', 'chronosynclastic', 'mars', 'titan', 'mercury', 'interplanetary', 'satellite', 'android', 'cosmos'],
        financial_nonfiction: ['vault', 'ledger', 'merchant', 'interest', 'credit', 'loan', 'capital', 'currency', 'profit', 'monopoly', 'market', 'startup', 'venture', 'investor', 'investors', 'revenue', 'equity', 'debt', 'shares', 'dividend', 'tariff', 'economy', 'guild', 'margin', 'margins', 'valuation', 'quarterly', 'earnings', 'fiscal', 'stock', 'stocks', 'shareholder', 'plant', 'manufacturing', 'semiconductor', 'figure', 'figures', 'billion', 'tech', 'technology', 'software'],
        medical_science: ['patient', 'patients', 'hospital', 'clinic', 'clinical', 'doctor', 'physician', 'surgeon', 'nurse', 'blood', 'cell', 'cells', 'tissue', 'organ', 'artery', 'arteries', 'vein', 'veins', 'vessel', 'vessels', 'diagnosis', 'symptom', 'symptoms', 'fever', 'virus', 'viral', 'bacteria', 'bacterial', 'pathogen', 'strain', 'strains', 'culture', 'cultures', 'laboratory', 'microscope', 'dna', 'rna', 'genome', 'protein', 'antibody', 'vaccine', 'trial', 'dose', 'dosage', 'therapy', 'treatment', 'ward', 'discharge', 'discharged', 'infection', 'immune', 'pathology', 'biopsy', 'mutation', 'membrane', 'biology', 'biological', 'medicine', 'medical', 'specimen', 'cardiology', 'coronary', 'lesion', 'benign', 'antiviral', 'aspirin', 'mg', 'spasm', 'stenosis', 'systolic', 'diastolic'],
        historical_diplomatic: ['king', 'queen', 'monarch', 'emperor', 'empress', 'throne', 'palace', 'crown', 'kingdom', 'empire', 'dynasty', 'treaty', 'ambassador', 'envoy', 'diplomat', 'diplomatic', 'courtier', 'courtiers', 'noble', 'nobles', 'nobility', 'aristocracy', 'duke', 'duchess', 'baron', 'earl', 'count', 'countess', 'prince', 'princess', 'chancellor', 'regent', 'realm', 'subject', 'subjects', 'vassal', 'feudal', 'estate', 'estates', 'manor', 'decree', 'edict', 'coronation', 'sovereign', 'imperial', 'royal', 'chamberlain', 'shah', 'vizier', 'tribute', 'monastic', 'archive', 'dispatch', 'clergy', 'provincial', 'chronicle'],
        clockwork_craft: ['clockmaker', 'watchmaker', 'watch', 'clock', 'mainspring', 'spring', 'escapement', 'gear', 'gears', 'cog', 'pendulum', 'brass', 'workshop', 'workbench', 'lathe', 'plaque', 'engraved', 'lantern', 'parchment', 'wax'],
        military_conflict: ['army', 'regiment', 'soldier', 'soldiers', 'arms', 'weapon', 'weapons', 'rifle', 'cannon', 'musket', 'battle', 'siege', 'trench', 'commander', 'patrol', 'sentry', 'guard', 'guards', 'bayonet', 'fortress', 'garrison', 'antiwar'],
        domestic_drama: ['kitchen', 'parlor', 'parlour', 'hearth', 'supper', 'tea', 'bedroom', 'family', 'sister', 'brother', 'mother', 'father', 'husband', 'wife', 'wedding', 'neighbor', 'cottage', 'garden', 'doorway'],
        technology_ai_business: [
            'startup', 'startups', 'founder', 'founders', 'algorithm', 'algorithms', 'algorithmic', 'ai',
            'automation', 'autonomous', 'neural', 'alignment', 'compute', 'silicon', 'platform', 'platforms',
            'software', 'proprietary', 'scalability', 'scalable', 'innovation', 'innovator', 'entrepreneur',
            'entrepreneurs', 'entrepreneurship', 'unicorn', 'moat', 'defensibility', 'distribution',
            'exponential', 'superintelligence', 'transformer', 'power law', 'venture capital', 'feedback loop',
            'feedback loops', 'network effect', 'network effects', 'creative monopoly', 'zero to one',
            'artificial intelligence', 'machine learning', 'last mover', 'economies of scale',
            'proprietary technology', 'silicon valley', 'product-market',
        ],
        history_information_networks: [
            'bureaucracy', 'bureaucratic', 'bureaucracies', 'propaganda', 'censorship', 'inquisition',
            'heresy', 'heretics', 'totalitarian', 'totalitarianism', 'populism', 'democracy', 'democratic',
            'algorithm', 'algorithms', 'algorithmic', 'database', 'databases', 'surveillance',
            'disinformation', 'misinformation', 'codex', 'scroll', 'scrolls', 'manuscript', 'manuscripts',
            'canon', 'dogma', 'infallible', 'infallibility', 'mythology', 'intersubjective', 'telegraph',
            'newspaper', 'newspapers', 'printing', 'pamphlet', 'pamphlets', 'self-correcting', 'autocracy',
            'autocratic', 'dictatorship', 'gutenberg', 'information network', 'information networks',
            'printing press', 'self-correcting mechanism', 'self-correcting mechanisms', 'witch hunt',
            'witch hunts', 'fictional entity', 'fictional entities', 'feedback loop', 'feedback loops',
            'mass media', 'social media', 'intersubjective reality', 'clay tablet', 'silicon curtain',
        ],
    };

    const DOMAIN_REGISTER_MAP = {
        nautical_maritime: 'literary_atmospheric',
        legal_courtroom: 'formal_legal_dramatic',
        philosophical_literary: 'philosophical_literary',
        leadership_ethics_essay: 'philosophical_essay',
        satirical_scifi: 'satirical_scifi',
        financial_nonfiction: 'analytical_nonfiction',
        technology_ai_business: 'analytical_tech_nonfiction',
        history_information_networks: 'analytical_historical_nonfiction',
        medical_science: 'scientific_medical',
        historical_diplomatic: 'historical_diplomatic',
        clockwork_craft: 'literary_historical',
        military_conflict: 'dramatic_historical',
        domestic_drama: 'intimate_domestic_literary',
        literary_narrative: 'literary_narrative',
    };

    const NONFICTION_DOMAIN_GLOSSARY = {
        technology_ai_business: {
            'power law': 'ხარისხობრივი კანონი',
            'venture capital': 'ვენჩურული კაპიტალი',
            'feedback loop': 'უკუკავშირის მარყუჟი',
            'startup': 'სტარტაპი',
            'monopoly': 'მონოპოლია',
            'creative monopoly': 'შემოქმედებითი მონოპოლია',
            'founder': 'დამფუძნებელი',
            'algorithm': 'ალგორითმი',
            'alignment': 'თანხვედრა',
            'network effect': 'ქსელური ეფექტი',
            'economies of scale': 'მასშტაბის ეფექტი',
            'proprietary technology': 'უნიკალური ტექნოლოგია',
            'last-mover advantage': 'ბოლო სვლის უპირატესობა',
            'artificial intelligence': 'ხელოვნური ინტელექტი',
            'self-correcting': 'თვითკორექტირებადი',
        },
        history_information_networks: {
            'information network': 'საინფორმაციო ქსელი',
            'printing press': 'საბეჭდი დაზგა',
            'self-correcting mechanism': 'თვითკორექტირებადი მექანიზმი',
            'self-correcting': 'თვითკორექტირებადი',
            'witch hunt': 'კუდიანებზე ნადირობა',
            'fictional entity': 'ფიქციური სუბიექტი',
            'feedback loop': 'უკუკავშირის მარყუჟი',
            'bureaucracy': 'ბიუროკრატია',
            'propaganda': 'პროპაგანდა',
            'algorithm': 'ალგორითმი',
            'disinformation': 'დეზინფორმაცია',
            'intersubjective reality': 'ინტერსუბიექტური რეალობა',
            'alignment': 'თანხვედრა',
            'censorship': 'ცენზურა',
        },
    };

    const NAME_STOPWORDS = new Set([
        'the', 'this', 'that', 'these', 'those', 'there', 'their', 'they', 'them', 'then',
        'when', 'where', 'what', 'which', 'while', 'with', 'without', 'within', 'would',
        'could', 'should', 'about', 'above', 'after', 'again', 'against', 'almost', 'along',
        'already', 'also', 'although', 'always', 'among', 'another', 'because', 'before',
        'behind', 'below', 'between', 'beyond', 'chapter', 'section', 'part', 'book',
        'prologue', 'epilogue', 'page', 'however', 'therefore', 'moreover', 'furthermore',
        'meanwhile', 'instead', 'perhaps', 'every', 'everyone', 'everything', 'nothing',
        'something', 'someone', 'anyone', 'first', 'second', 'third', 'many', 'most',
        'much', 'more', 'some', 'such', 'only', 'other', 'others', 'even', 'still', 'never',
        'ever', 'just', 'very', 'here', 'from', 'into', 'onto', 'over', 'under', 'through',
        'during', 'until', 'since', 'though', 'monday', 'tuesday', 'wednesday', 'thursday',
        'friday', 'saturday', 'sunday', 'january', 'february', 'march', 'april', 'may',
        'june', 'july', 'august', 'september', 'october', 'november', 'december',
        'lower', 'upper', 'bank', 'order', 'speaker', 'league', 'court', 'prison', 'river',
        'watch', 'spring', 'north', 'south', 'east', 'west', 'street', 'road', 'bridge',
        'hall', 'house', 'room', 'door', 'window', 'night', 'morning', 'evening', 'winter',
        'summer', 'autumn', 'end', 'one', 'two', 'three', 'four', 'five', 'apparently',
        'suddenly', 'finally', 'slowly', 'quietly', 'inside', 'outside', 'neither', 'either',
        'yet', 'but', 'and', 'for', 'nor', 'not', 'yes', 'now', 'all', 'his', 'her', 'its',
        'our', 'your', 'she', 'him', 'who', 'whom', 'whose',
        'boston', 'london', 'paris', 'rome', 'vienna', 'berlin', 'moscow', 'tokyo', 'athens',
        'chicago', 'madrid', 'lisbon', 'venice', 'florence', 'tbilisi', 'mtskheta', 'svaneti',
        'persian', 'ottoman', 'russian', 'french', 'british', 'english', 'german', 'georgian',
        'greek', 'roman', 'european', 'american', 'asian', 'spanish', 'italian', 'turkish',
        'byzantine', 'venetian', 'scottish', 'irish', 'dutch', 'polish', 'austrian',
        'danish', 'swedish', 'norwegian', 'chinese', 'japanese', 'indian', 'african',
        'servant', 'leader', 'leaders', 'leadership', 'institution', 'institutions',
        'society', 'community', 'journey', 'create', 'are', 'how', 'why', 'folk',
        'high', 'pages', 'center', 'centre', 'press', 'suite', 'university', 'college',
        'school', 'schools', 'church', 'business', 'government', 'education', 'foundation',
        'trustee', 'trustees', 'committee', 'board', 'servant and', 'quakers',
        'dangerously', 'declaration', 'man', 'men', 'woman', 'women', 'people',
        'paper', 'essay', 'world', 'life', 'time', 'times', 'work', 'power', 'truth',
        'spirit', 'nature', 'mind', 'heart', 'way', 'day', 'days', 'year', 'years',
        'new', 'old', 'good', 'great', 'best', 'better', 'true', 'free', 'real',
        'human', 'modern', 'public', 'private', 'social', 'moral', 'ethical', 'common',
        'general', 'special', 'optimal', 'optimum', 'withdrawal', 'acceptance', 'empathy',
        'foresight', 'awareness', 'persuasion', 'stewardship', 'healing', 'listening',
        'building', 'serving', 'leading', 'concept', 'principle', 'problem', 'problems',
        'question', 'answer', 'meaning', 'purpose', 'vision', 'dream', 'goal', 'test',
        'art', 'craft', 'back', 'down', 'away', 'upon', 'toward', 'towards',
    ]);

    const ALLCAPS_EXCLUDED = new Set([
        'THE END', 'PART ONE', 'PART TWO', 'PART THREE', 'CHAPTER ONE', 'CHAPTER TWO',
        'CHAPTER THREE', 'BOOK ONE', 'BOOK TWO', 'LOWER BANK', 'UPPER BANK',
        'HIGH COURT', 'THE ORDER', 'THE SPEAKER', 'THE LEAGUE',
    ]);

    const FORMAL_TITLE_RE = /\b(Elder Magistrate|Chief Magistrate|High Magistrate|Lord Magistrate|Elder|Magistrate|Judge|Justice|Doctor|Dr\.|Professor|Prof\.|Lord|Lady|Sir|Madam|Madame|Master|Captain|Commander|General|Colonel|Inspector|Minister|Governor|Mayor|Bishop|Chancellor|Warden|Monsieur|Herr|Mr\.|Mrs\.|Ms\.)\s+([A-Z][a-z]{2,20}(?:\s+[A-Z]\.?)?(?:\s+[A-Z][a-z]{2,20})?)\b/g;
    const FORMAL_HONORIFIC_RE = /\b(?:Your\s+Honor|Your\s+Honour|Your\s+Excellency|Your\s+Grace|Your\s+Lordship|Elder\s+Magistrate|the\s+Magistrate|the\s+Judge|the\s+Speaker)\b/;
    const INTIMATE_KIN_BEFORE_RE = /\b(?:my|his|her|our|their|younger|older|elder|little|dear|dearest|beloved)\s+(?:younger\s+|older\s+|little\s+|dear\s+)?(sister|brother|mother|father|daughter|son|wife|husband|friend|child|niece|nephew|cousin),?\s+([A-Z][a-z]{2,20})\b/g;
    const INTIMATE_KIN_AFTER_RE = /\b([A-Z][a-z]{2,20}),\s+(?:my|his|her|our)\s+(?:younger\s+|older\s+|little\s+|dear\s+)?(sister|brother|mother|father|daughter|son|wife|husband|friend|child)\b/g;
    const DEFINITE_ENTITY_RE = /\b[Tt]he\s+(Order|Speaker|League|Magistrate|Judge|Court|Watch|Council|Brotherhood|Guild|Warden|Crown|Captain|Clockmaker)\b/g;
    const ALLCAPS_NAME_RE = /\b([A-Z]{2,18})(?:\s+([A-Z]\.))?\s+([A-Z]{2,18})\b/g;

    function escapeRegex(s) {
        return String(s || '').replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    }

    function countMatches(str, re) {
        const cloned = new RegExp(re.source, re.flags.includes('g') ? re.flags : re.flags + 'g');
        let n = 0;
        while (cloned.exec(str) !== null) n++;
        return n;
    }

    const RUNNING_PAGE_FOOTER_RE = /^[ \t]*(?!(?:See|On|Turn|Read|Go|From|In|At|By|Compare|Refer)\b)[^\n.!?]{3,80}\s+Page\s+\d{1,4}[ \t]*\r?(?:\n|$)/gm;
    const ALLCAPS_HEADER_CONNECTORS = new Set(['AND', 'AS', 'OF', 'THE', 'FOR', 'TO', 'IN', 'ON', 'OR', 'NOT', 'WHO', 'WHAT', 'HOW', 'WHY', 'ARE', 'IS']);

    function stripRunningPageFooters(text) {
        const s = String(text || '');
        if (!s.includes('\n')) return s;
        return s.replace(RUNNING_PAGE_FOOTER_RE, '');
    }

    function stripQuotedDialogue(text) {
        return String(text || '').replace(/[„“"][^„“”"\n]{1,600}[“”"]/g, ' ');
    }

    function detectPovAndTense(chapterText) {
        const narration = stripQuotedDialogue(stripRunningPageFooters(chapterText || ''));
        const firstP = countMatches(narration, /\b(?:I|my|me|mine|myself|we|our|ours)\b/g);
        const thirdP = countMatches(narration, /\b(?:he|him|his|himself|she|her|hers|herself|they|them|their|themselves)\b/gi);
        const secondP = countMatches(narration, /\b(?:you|your|yours|yourself)\b/gi);

        const pastMarkers = countMatches(
            narration,
            /\b(?:was|were|had|said|looked|walked|turned|stood|sat|heard|knew|felt|came|went|took|gave|made|spoke|replied|whispered|asked|held|saw|found|opened|closed|wrote|told|left|began|kept|ran|shook|nodded|paused|stared|stepped|pulled|pushed|struck)\b/gi
        ) + countMatches(narration, /\b[a-z]{4,}ed\b/g);
        const presentMarkers = countMatches(
            narration,
            /\b(?:is|are|has|have|does|do|means|shows|reveals|argues|explains|becomes|remains|moves|stands|looks|says|speaks|writes|holds|opens|walks|believes|creates|leads|serves|wants|needs|seeks|asks|suggests|requires|responds|governs|builds|grows|counts|matters|fails|succeeds|must|cannot)\b/gi
        );
        const analyticalMarkers = countMatches(
            narration,
            /\b(?:therefore|however|moreover|consequently|hypothesis|monopoly|market|algorithm|principle|evidence|analysis|strategy|economy|system|society|modern|century|leadership|institution|institutions|servant|community|ethics|moral|purpose|responsibility)\b/gi
        );
        const evidentialCues = /\b(?:apparently|allegedly|evidently|reportedly|supposedly|rumor\s+had\s+it|rumour\s+had\s+it|had\s+apparently|had\s+evidently|must\s+have\s+\w+(?:ed|en|written|spoken|taken|given))\b/i.test(chapterText || '');

        let pov = 'third_person';
        if (firstP >= Math.max(3, Math.floor(thirdP * 1.15))) pov = 'first_person';
        else if (secondP >= Math.max(5, firstP + thirdP)) pov = 'second_person';

        const tense = presentMarkers > pastMarkers * 1.15 ? 'present' : 'past';
        const povTense = (tense === 'present' && analyticalMarkers >= 3 && pov !== 'first_person')
            ? 'present_analytical'
            : `${pov}_${tense}`;

        const kaScreeveMap = {
            first_person_past: '1st-person past (მე; Series II Aorist/Imperfect; Ergative -მა/-მ on transitive aorist)',
            first_person_present: '1st-person present (მე; Series I Present)',
            third_person_past: '3rd-person past (Series II Aorist/Imperfect; Ergative -მა/-მ; pro-drop redundant pronouns)',
            third_person_present: '3rd-person present (Series I Present; pro-drop redundant pronouns)',
            present_analytical: 'present analytical exposition (Series I Present; concise intellectual Georgian)',
            second_person_past: '2nd-person past (Series II Aorist/Imperfect)',
            second_person_present: '2nd-person present (Series I Present)',
        };
        let guidance = kaScreeveMap[povTense] || kaScreeveMap.third_person_past;
        if (evidentialCues) {
            guidance += '; Series III evidentials (თურმე + Dative -ს/მას + -ია/-ებია)';
        }
        return { pov, tense, povTense, pov_tense: povTense, evidentialCues, evidential_cues: evidentialCues, kaScreeveGuidance: guidance, ka_screeve_guidance: guidance };
    }

    function detectDomainAndRegister(chapterText, bookTitle = '') {
        const combined = `${bookTitle || ''}\n${chapterText || ''}`.toLowerCase();
        const tokens = combined.match(/[a-z]+(?:-[a-z]+)?/g) || [];
        const counts = Object.create(null);
        for (const t of tokens) counts[t] = (counts[t] || 0) + 1;

        const scores = {};
        for (const [domain, words] of Object.entries(DOMAIN_SIGNALS)) {
            let sc = 0;
            for (const w of words) {
                if (w.includes(' ')) {
                    const hits = countMatches(combined, new RegExp(`\\b${escapeRegex(w)}\\b`, 'gi'));
                    if (hits) sc += Math.min(6, hits * 3);
                } else if (counts[w]) {
                    sc += Math.min(4, counts[w]);
                }
            }
            if (sc > 0) scores[domain] = sc;
        }
        const ranked = Object.entries(scores).sort((a, b) => (b[1] - a[1]) || a[0].localeCompare(b[0]));
        let domain = 'literary_narrative';
        let secondaryDomain = '';
        if (ranked.length && ranked[0][1] >= 2) {
            domain = ranked[0][0];
            if (ranked.length >= 2 && ranked[1][1] >= Math.max(2, Math.floor(ranked[0][1] / 2))) {
                secondaryDomain = ranked[1][0];
            }
        }
        const register = DOMAIN_REGISTER_MAP[domain] || 'literary_narrative';
        return { domain, secondaryDomain, secondary_domain: secondaryDomain, register, domainScores: scores };
    }

    function extractCharactersAndFormality(chapterText, bookGlossary = null) {
        const text = stripRunningPageFooters(chapterText || '');
        const characters = new Map();

        function upsert(name, formality = 'neutral', role = '', weight = 1, allcaps = false) {
            const clean = String(name || '').replace(/\s+/g, ' ').replace(/^[ ,.;:!?'"“”„]+|[ ,.;:!?'"“”„]+$/g, '');
            if (!clean || clean.length < 2) return;
            if (NAME_STOPWORDS.has(clean.toLowerCase()) || /^[IVXLCDM]{1,6}\.?$/.test(clean)) return;
            let existingKey = null;
            for (const k of characters.keys()) {
                if (k.toLowerCase() === clean.toLowerCase()) { existingKey = k; break; }
            }
            if (!existingKey) {
                characters.set(clean, { name: clean, mentions: weight, formality, role, allcapsSource: allcaps, allcaps_source: allcaps });
            } else {
                const rec = characters.get(existingKey);
                rec.mentions += weight;
                if (formality !== 'neutral' && rec.formality === 'neutral') rec.formality = formality;
                if (role && !rec.role) rec.role = role;
                if (allcaps) { rec.allcapsSource = true; rec.allcaps_source = true; }
            }
        }

        const allcapsNames = [];
        for (const m of text.matchAll(ALLCAPS_NAME_RE)) {
            const firstW = m[1], midI = m[2], lastW = m[3];
            const raw = [firstW, midI, lastW].filter(Boolean).join(' ');
            if (
                ALLCAPS_EXCLUDED.has(raw)
                || NAME_STOPWORDS.has(firstW.toLowerCase())
                || NAME_STOPWORDS.has(lastW.toLowerCase())
                || ALLCAPS_HEADER_CONNECTORS.has(firstW)
                || ALLCAPS_HEADER_CONNECTORS.has(lastW)
            ) continue;
            if (/^[IVXLCDM]+$/.test(firstW) || /^[IVXLCDM]+$/.test(lastW)) continue;
            const norm = raw.split(' ').map(tok => /^[A-Z]\.$/.test(tok) ? tok : (tok[0] + tok.slice(1).toLowerCase())).join(' ');
            if (!allcapsNames.includes(norm)) allcapsNames.push(norm);
            upsert(norm, 'neutral', 'proper_name', 3, true);
        }

        for (const m of text.matchAll(FORMAL_TITLE_RE)) {
            const title = m[1].trim();
            const person = m[2].trim();
            if (NAME_STOPWORDS.has(person.split(/\s+/)[0].toLowerCase())) continue;
            upsert(`${title} ${person}`, 'formal_tqven', title.toLowerCase(), 3);
        }

        const definiteEntities = Object.create(null);
        for (const m of text.matchAll(DEFINITE_ENTITY_RE)) {
            const ent = `the ${m[1]}`;
            definiteEntities[ent] = (definiteEntities[ent] || 0) + 1;
        }
        for (const [ent, cnt] of Object.entries(definiteEntities)) {
            if (['the speaker', 'the magistrate', 'the judge', 'the warden', 'the captain'].includes(ent.toLowerCase())) {
                upsert(ent, 'formal_tqven', 'titled_role', cnt + 1);
            }
        }

        const hasHonorifics = FORMAL_HONORIFIC_RE.test(text);

        for (const m of text.matchAll(INTIMATE_KIN_BEFORE_RE)) {
            upsert(m[2].trim(), 'intimate_shen', m[1].toLowerCase(), 3);
        }
        for (const m of text.matchAll(INTIMATE_KIN_AFTER_RE)) {
            upsert(m[1].trim(), 'intimate_shen', m[2].toLowerCase(), 3);
        }

        const midCounts = Object.create(null);
        for (const m of text.matchAll(/(?<=[a-z,;:]\s)([A-Z][a-z]{2,20})\b/g)) {
            const nm = m[1];
            if (!NAME_STOPWORDS.has(nm.toLowerCase())) midCounts[nm] = (midCounts[nm] || 0) + 1;
        }
        for (const m of text.matchAll(/\b([A-Z][a-z]{2,20})\s+(?:said|asked|replied|whispered|murmured|answered|nodded|smiled|sighed|cried|turned|stared|held|spoke)\b/g)) {
            const nm = m[1];
            if (!NAME_STOPWORDS.has(nm.toLowerCase())) midCounts[nm] = (midCounts[nm] || 0) + 1;
        }

        const existingKeys = Array.from(characters.keys());
        for (const [nm, cnt] of Object.entries(midCounts)) {
            if (cnt < 2) continue;
            const parent = existingKeys.find(full => full !== nm && full.split(/\s+/).includes(nm));
            if (parent) characters.get(parent).mentions += cnt;
            else upsert(nm, 'neutral', 'character', cnt);
        }

        const rankedChars = Array.from(characters.values())
            .sort((a, b) => (Number(b.formality !== 'neutral') - Number(a.formality !== 'neutral'))
                || (Number(b.allcapsSource) - Number(a.allcapsSource))
                || (b.mentions - a.mentions)
                || a.name.localeCompare(b.name))
            .slice(0, 10);

        const formalNames = rankedChars.filter(c => c.formality === 'formal_tqven').map(c => c.name).slice(0, 4);
        const intimateNames = rankedChars
            .filter(c => c.formality === 'intimate_shen')
            .map(c => (c.role && c.role !== 'character') ? `${c.name}(${c.role})` : c.name)
            .slice(0, 4);

        const tvParts = [];
        if (formalNames.length) tvParts.push('formal თქვენ: ' + formalNames.join(', '));
        else if (hasHonorifics) tvParts.push('formal თქვენ for authority/officials');
        if (intimateNames.length) tvParts.push('intimate შენ: ' + intimateNames.join(', '));

        return {
            characters: rankedChars,
            allcapsNames,
            allcaps_names: allcapsNames,
            definiteEntities: Object.keys(definiteEntities).sort(),
            formalNames,
            formal_names: formalNames,
            intimateNames,
            intimate_names: intimateNames,
            tvGuidance: tvParts.join('; '),
            tv_guidance: tvParts.join('; '),
        };
    }

    function senseEvidence(text) {
        const low = String(text || '').toLowerCase();
        return {low, tokens: new Set(low.match(/[a-z]+(?:-[a-z]+)?/g) || [])};
    }

    function scorePolysemeSense(text, sense, lemma, evidence = senseEvidence) {
        if (sense.requireTitleCase) {
            const cap = lemma.charAt(0).toUpperCase() + lemma.slice(1);
            const hasCap = new RegExp(`\\b${cap}\\s+[A-Z][a-z]+\\b`).test(text)
                || new RegExp(`\\b[Tt]he\\s+${cap}\\b`).test(text)
                || new RegExp(`\\b${cap}(?:'s|s')\\b`).test(text);
            if (!hasCap) return 0;
        }
        const {low, tokens} = evidence(text);
        let score = 0;
        for (const pat of (sense.strongPhrases || [])) {
            const hits = countMatches(text, pat);
            if (hits) score += 5 * Math.min(3, hits);
        }
        if (sense.titleCaseBonus) {
            const cap = lemma.charAt(0).toUpperCase() + lemma.slice(1);
            const reThe = new RegExp(`\\b[Tt]he\\s+${cap}\\b`);
            const reMid = new RegExp(`(?<=[a-z,;:]\\s)${cap}\\b`);
            if (reThe.test(text) || reMid.test(text)) score += sense.titleCaseBonus;
        }
        for (const sig of (sense.signals || [])) {
            if (sig.includes(' ')) {
                if (low.includes(sig)) score += 2;
            } else if (tokens.has(sig)) {
                score += 2;
            }
        }
        return score;
    }

    function disambiguateChapterPolysemes(chapterText, bookTitle = '', maxItems = 14) {
        const text = String(chapterText || '');
        if (!text.trim()) return [];
        const fullContext = `${bookTitle || ''}\n${text}`;
        const paragraphs = text.split(/\n\s*\n/).map(p => p.trim()).filter(Boolean);
        if (!paragraphs.length) paragraphs.push(text.trim());

        const results = [];
        const byText = new Map();
        function evidence(part) {
            if (!byText.has(part)) byText.set(part, senseEvidence(part));
            return byText.get(part);
        }
        for (const [lemma, entry] of Object.entries(POLYSEME_LEXICON)) {
            const occ = countMatches(text, entry.pattern);
            if (!occ) continue;
            const occParas = paragraphs.filter(p => countMatches(p, entry.pattern) > 0);
            const activeParas = occParas.length ? occParas : paragraphs;

            const scored = entry.senses.map(s => {
                const chSc = scorePolysemeSense(fullContext, s, lemma, evidence);
                const locSc = activeParas.reduce((sum, p) => sum + scorePolysemeSense(p, s, lemma, evidence), 0);
                return { combined: locSc * 3 + chSc, locSc, chSc, sense: s };
            });
            scored.sort((a, b) => (b.combined - a.combined) || (b.locSc - a.locSc) || (b.chSc - a.chSc));
            const best = scored[0];
            const second = scored[1] || null;
            if (!best || (best.chSc < 2 && best.locSc < 2)) continue;

            let contrast = null;
            if (second && activeParas.length >= 2 && second.locSc >= 5) {
                let primaryWins = 0;
                let secondaryWins = 0;
                for (const para of activeParas) {
                    const lb = scorePolysemeSense(para, best.sense, lemma, evidence);
                    const ls = scorePolysemeSense(para, second.sense, lemma, evidence);
                    if (lb >= 3 && lb > ls) primaryWins++;
                    else if (ls >= 5 && ls > lb) secondaryWins++;
                }
                if (primaryWins >= 1 && secondaryWins >= 1) {
                    contrast = {
                        senseId: second.sense.id,
                        sense_id: second.sense.id,
                        ka: second.sense.ka,
                        label: second.sense.label,
                        kaStems: [...second.sense.kaStems],
                    };
                }
            }

            results.push({
                lemma,
                occurrences: occ,
                senseId: best.sense.id,
                sense_id: best.sense.id,
                ka: best.sense.ka,
                label: best.sense.label,
                kaStems: [...best.sense.kaStems],
                score: best.combined,
                confidence: Math.max(1, best.combined - (contrast ? 0 : (second ? second.combined : 0))),
                contrast,
                competingSenses: scored.slice(1).map(item => ({
                    senseId: item.sense.id,
                    ka: item.sense.ka,
                    kaStems: [...item.sense.kaStems],
                    signals: [...(item.sense.signals || [])],
                    strongPhrases: [...(item.sense.strongPhrases || [])],
                })),
            });
        }

        results.sort((a, b) => (Number(!!b.contrast) - Number(!!a.contrast))
            || (b.score - a.score)
            || (b.occurrences - a.occurrences)
            || a.lemma.localeCompare(b.lemma));
        return results.slice(0, maxItems);
    }

    function formatChapterContextBrief(brief, maxChars = 680) {
        if (!brief || typeof brief !== 'object') return '';
        const lines = ['[Chapter Context Brief]'];
        const targetLang = brief.targetLang || brief.target_lang || 'ka';
        const povTense = brief.povTense || brief.pov_tense || 'third_person_past';
        const screeve = brief.kaScreeveGuidance || brief.ka_screeve_guidance || '';
        lines.push((screeve && targetLang === 'ka') ? `POV/Tense: ${povTense} (${screeve})` : `POV/Tense: ${povTense}`);

        const domain = brief.domain || 'literary_narrative';
        const sec = brief.secondaryDomain || brief.secondary_domain || '';
        const reg = brief.register || 'literary_narrative';
        lines.push(`Setting/Register: ${sec ? `${domain}+${sec}` : domain} | ${reg}`);

        const charBits = [];
        const allcaps = brief.allcapsNames || brief.allcaps_names || [];
        if (allcaps.length) charBits.push('Names(transliterate): ' + allcaps.slice(0, 3).join(', '));
        const tv = brief.tvGuidance || brief.tv_guidance || '';
        if (tv && targetLang === 'ka') charBits.push(`T-V ${tv}`);
        else if (Array.isArray(brief.characters) && brief.characters.length) {
            const names = brief.characters.slice(0, 4).map(c => c?.name).filter(Boolean);
            if (names.length) charBits.push('Characters: ' + names.join(', '));
        }
        if (charBits.length) lines.push('Roster: ' + charBits.join('; '));

        const polysemes = brief.polysemes || [];
        if (polysemes.length && targetLang === 'ka') {
            const senseItems = polysemes.slice(0, 14).map(p => (
                p.contrast
                    ? `${p.lemma}=>${p.ka}(${p.label})/${p.contrast.ka}(${p.contrast.label})`
                    : `${p.lemma}=>${p.ka}`
            ));
            if (senseItems.length) lines.push('Word Senses: ' + senseItems.join('; '));
        }
        const kaCanonicalNames = brief.kaCanonicalNames || brief.ka_canonical_names || [];
        const srcLang = brief.sourceLang || brief.source_lang || 'en';
        if (kaCanonicalNames.length && srcLang === 'ka' && targetLang === 'en') {
            lines.push('Canonical Names: ' + kaCanonicalNames.slice(0, 10).map(([ka, en]) => `${ka}=>${en}`).join('; '));
        }
        const charGenders = brief.characterGenders || brief.character_genders || {};
        if (srcLang === 'ka' && targetLang === 'en' && charGenders && typeof charGenders === 'object') {
            const entries = Object.entries(charGenders).slice(0, 8);
            if (entries.length) {
                lines.push('Character Genders: ' + entries.map(([nm, pron]) => `${nm}=>${pron}`).join('; '));
            }
        }
        if (srcLang === 'ka' && targetLang === 'en' && (brief.evidentialCues || brief.evidential_cues)) {
            lines.push('KA->EN Nuance: preserve Series III evidentials (თურმე => apparently/evidently/it turned out) and natural idiomatic English.');
        }
        const domGlossaryHits = brief.domainGlossaryHits || brief.domain_glossary_hits || [];
        if (domGlossaryHits.length && targetLang === 'ka' && NONFICTION_DOMAIN_GLOSSARY[domain]) {
            lines.push('Domain Terms: ' + domGlossaryHits.slice(0, 10).map(([en, ka]) => `${en}=>${ka}`).join('; '));
        }
        lines.push('[/Chapter Context Brief]');
        let rendered = lines.join('\n');
        if (rendered.length > maxChars) {
            const endTag = '\n[/Chapter Context Brief]';
            rendered = rendered.slice(0, maxChars - endTag.length).replace(/[ ;,\n]+$/, '') + endTag;
        }
        return rendered;
    }

    const KA_GENDER_PATTERNS = [
        // Female Georgian names & kinship/role terms -> she/her
        ['ნინო', 'she/her', /(?<![\u10A0-\u10FF])ნინო(?:მ|ს|სი|სთან|სთვის|ზე|ც|ვ)?(?![ა-ჰ])/],
        ['თამარი', 'she/her', /(?<![\u10A0-\u10FF])თამარ(?:ი|მა|ს|ის|თან|ისთვის|ზე|ც|ო)?(?![ა-ჰ])/],
        ['მარიამი', 'she/her', /(?<![\u10A0-\u10FF])მარიამ(?:ი|მა|ს|ის|თან|ისთვის|ზე|ც)?(?![ა-ჰ])/],
        ['ეკა', 'she/her', /(?<![\u10A0-\u10FF])ეკა(?:მ|ს|სი|სთან|სთვის|ზე|ც)?(?![ა-ჰ])/],
        ['ეკატერინე', 'she/her', /(?<![\u10A0-\u10FF])ეკატერინე(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['ანა', 'she/her', /(?<![\u10A0-\u10FF])ანა(?:მ|ს|სი|სთან|სთვის|ზე|ც)?(?![ა-ჰ])/],
        ['ქეთევანი', 'she/her', /(?<![\u10A0-\u10FF])ქეთევან(?:ი|მა|ს|ის|თან|ზე|ც)?(?![ა-ჰ])/],
        ['ქეთი', 'she/her', /(?<![\u10A0-\u10FF])ქეთი(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['მაია', 'she/her', /(?<![\u10A0-\u10FF])მაია(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['ელენე', 'she/her', /(?<![\u10A0-\u10FF])ელენე(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['სოფო', 'she/her', /(?<![\u10A0-\u10FF])სოფო(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['სოფიო', 'she/her', /(?<![\u10A0-\u10FF])სოფიო(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['ნათია', 'she/her', /(?<![\u10A0-\u10FF])ნათია(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['მზია', 'she/her', /(?<![\u10A0-\u10FF])მზია(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['მანანა', 'she/her', /(?<![\u10A0-\u10FF])მანანა(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['ლალი', 'she/her', /(?<![\u10A0-\u10FF])ლალი(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['ლია', 'she/her', /(?<![\u10A0-\u10FF])ლია(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['ნაირა', 'she/her', /(?<![\u10A0-\u10FF])ნაირა(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['სალომე', 'she/her', /(?<![\u10A0-\u10FF])სალომე(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['თეა', 'she/her', /(?<![\u10A0-\u10FF])თეა(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['ხათუნა', 'she/her', /(?<![\u10A0-\u10FF])ხათუნა(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['თინათინი', 'she/her', /(?<![\u10A0-\u10FF])თინათინ(?:ი|მა|ს|ის|თან|ზე|ც)?(?![ა-ჰ])/],
        ['ნესტანი', 'she/her', /(?<![\u10A0-\u10FF])ნესტან(?:ი|მა|ს|ის|თან|ზე|ც)?(?![ა-ჰ])/],
        ['დედა', 'she/her', /(?<![\u10A0-\u10FF])დედ(?:ა|ამ|ას|ის|აჩემი|აჩემმა|აჩემს|ამისი|ამისმა|აშენი|ასთან|აც)(?![ა-ჰ])/],
        ['ბებია', 'she/her', /(?<![\u10A0-\u10FF])ბები(?:ა|ამ|ას|ის|აჩემი|აჩემმა|აჩემს|ამისი|ასთან|აც)(?![ა-ჰ])/],
        ['გოგონა', 'she/her', /(?<![\u10A0-\u10FF])გოგონ(?:ა|ამ|ას|ის|ასთან|აზე|აც)(?![ა-ჰ])/],
        ['დედოფალი', 'she/her', /(?<![\u10A0-\u10FF])დედოფ(?:ალი|ალმა|ალს|ლის|ალთან|ალო)(?![ა-ჰ])/],
        // Male Georgian names & kinship/role terms -> he/him
        ['გიორგი', 'he/him', /(?<![\u10A0-\u10FF])გიორგი(?:მ|ს|სი|სთან|სთვის|ზე|ც)?(?![ა-ჰ])/],
        ['დავითი', 'he/him', /(?<![\u10A0-\u10FF])დავით(?:ი|მა|ს|ის|თან|ისთვის|ზე|ც)?(?![ა-ჰ])/],
        ['ირაკლი', 'he/him', /(?<![\u10A0-\u10FF])ირაკლი(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['ლევანი', 'he/him', /(?<![\u10A0-\u10FF])ლევან(?:ი|მა|ს|ის|თან|ზე|ც)?(?![ა-ჰ])/],
        ['ნიკა', 'he/him', /(?<![\u10A0-\u10FF])ნიკა(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['ნიკოლოზი', 'he/him', /(?<![\u10A0-\u10FF])ნიკოლოზ(?:ი|მა|ს|ის|თან|ზე|ც)?(?![ა-ჰ])/],
        ['ალექსანდრე', 'he/him', /(?<![\u10A0-\u10FF])ალექსანდრე(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['ლუკა', 'he/him', /(?<![\u10A0-\u10FF])ლუკა(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['ზურაბი', 'he/him', /(?<![\u10A0-\u10FF])ზურაბ(?:ი|მა|ს|ის|თან|ზე|ც)?(?![ა-ჰ])/],
        ['თორნიკე', 'he/him', /(?<![\u10A0-\u10FF])თორნიკე(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['ვახტანგი', 'he/him', /(?<![\u10A0-\u10FF])ვახტანგ(?:ი|მა|ს|ის|თან|ზე|ც)?(?![ა-ჰ])/],
        ['ბექა', 'he/him', /(?<![\u10A0-\u10FF])ბექა(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['მიხეილი', 'he/him', /(?<![\u10A0-\u10FF])მიხეილ(?:ი|მა|ს|ის|თან|ზე|ც)?(?![ა-ჰ])/],
        ['ილია', 'he/him', /(?<![\u10A0-\u10FF])ილია(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['შოთა', 'he/him', /(?<![\u10A0-\u10FF])შოთა(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['აკაკი', 'he/him', /(?<![\u10A0-\u10FF])აკაკი(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['ვაჟა', 'he/him', /(?<![\u10A0-\u10FF])ვაჟა(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['ერეკლე', 'he/him', /(?<![\u10A0-\u10FF])ერეკლე(?:მ|ს|სი|სთან|ზე|ც)?(?![ა-ჰ])/],
        ['ავთანდილი', 'he/him', /(?<![\u10A0-\u10FF])ავთანდილ(?:ი|მა|ს|ის|თან|ზე|ც)?(?![ა-ჰ])/],
        ['ტარიელი', 'he/him', /(?<![\u10A0-\u10FF])ტარიელ(?:ი|მა|ს|ის|თან|ზე|ც)?(?![ა-ჰ])/],
        ['მამა', 'he/him', /(?<![\u10A0-\u10FF])მამ(?:ა|ამ|ას|ის|აჩემი|აჩემმა|აჩემს|ამისი|ამისმა|აშენი|ასთან|აც)(?![ა-ჰ])/],
        ['პაპა', 'he/him', /(?<![\u10A0-\u10FF])პაპ(?:ა|ამ|ას|ის|აჩემი|აჩემმა|აჩემს|ამისი|ასთან|აც)(?![ა-ჰ])/],
        ['ბაბუა', 'he/him', /(?<![\u10A0-\u10FF])ბაბუ(?:ა|ამ|ას|ის|აჩემი|აჩემმა|აჩემს|ამისი|ასთან|აც)(?![ა-ჰ])/],
        ['მეფე', 'he/him', /(?<![\u10A0-\u10FF])მეფე(?:მ|ს|სი|სთან|ო|ც)?(?![ა-ჰ])/],
        ['ბიჭი', 'he/him', /(?<![\u10A0-\u10FF])ბიჭ(?:ი|მა|ს|ის|თან|ო|ც)(?![ა-ჰ])/],
    ];

    function detectGeorgianCharacterGenders(chapterText) {
        const text = String(chapterText || '');
        if (!text || !/[\u10A0-\u10FF]/.test(text)) return {};
        const found = [];
        for (const [label, pronoun, pat] of KA_GENDER_PATTERNS) {
            const m = pat.exec(text);
            if (m) found.push([m.index, label, pronoun]);
        }
        found.sort((a, b) => a[0] - b[0]);
        const out = {};
        for (const [, label, pronoun] of found.slice(0, 10)) {
            if (!out[label]) out[label] = pronoun;
        }
        return out;
    }

    function buildChapterContextBrief(chapterText, sourceLangOrOpts = 'en', targetLang = 'ka', bookTitle = '', bookGlossary = null) {
        let src = 'en', tgt = 'ka', title = '', glossary = null;
        if (sourceLangOrOpts && typeof sourceLangOrOpts === 'object') {
            src = String(sourceLangOrOpts.sourceLang || sourceLangOrOpts.source_lang || 'en').trim().toLowerCase().slice(0, 2);
            tgt = String(sourceLangOrOpts.targetLang || sourceLangOrOpts.target_lang || 'ka').trim().toLowerCase().slice(0, 2);
            title = String(sourceLangOrOpts.bookTitle || sourceLangOrOpts.book_title || '');
            glossary = sourceLangOrOpts.bookGlossary || sourceLangOrOpts.book_glossary || null;
        } else {
            src = String(sourceLangOrOpts || 'en').trim().toLowerCase().slice(0, 2);
            tgt = String(targetLang || 'ka').trim().toLowerCase().slice(0, 2);
            title = String(bookTitle || '');
            glossary = bookGlossary || null;
        }

        const text = String(chapterText || '').trim();
        if (!text) {
            return {
                version: VERSION,
                sourceLang: src, source_lang: src,
                targetLang: tgt, target_lang: tgt,
                bookTitle: title, book_title: title,
                pov: 'third_person', tense: 'past', povTense: 'third_person_past', pov_tense: 'third_person_past',
                evidentialCues: false, kaScreeveGuidance: '',
                domain: 'literary_narrative', secondaryDomain: '', register: 'literary_narrative',
                characters: [], allcapsNames: [], allcaps_names: [], definiteEntities: [],
                formalNames: [], intimateNames: [], tvGuidance: '', tv_guidance: '',
                domainGlossaryHits: [], domain_glossary_hits: [],
                polysemes: [], kaCanonicalNames: [], ka_canonical_names: [],
                characterGenders: {}, character_genders: {},
                briefText: '', brief_text: '',
            };
        }

        const povInfo = detectPovAndTense(text);
        const domInfo = detectDomainAndRegister(text, title);
        const charInfo = extractCharactersAndFormality(text, glossary);
        const polysemes = src === 'en' ? disambiguateChapterPolysemes(text, title) : [];
        const kaCanonicalNames = [];
        let characterGenders = {};
        if (src === 'ka') {
            characterGenders = detectGeorgianCharacterGenders(text);
            const kaEvidential = /(?<![\u10A0-\u10FF])(?:თურმე|ალბათ|როგორც\s+ჩანს|თითქოს)(?![ა-ჰ])/.test(text);
            const kaFirstP = (text.match(/(?<![\u10A0-\u10FF])(?:მე|ჩემი|ჩემს|ჩვენ|ჩვენი)(?![ა-ჰ])/g) || []).length;
            if (kaFirstP >= 2) {
                povInfo.pov = 'first_person';
                povInfo.povTense = `first_person_${povInfo.tense}`;
                povInfo.pov_tense = povInfo.povTense;
            }
            if (kaEvidential) {
                povInfo.evidentialCues = true;
                povInfo.evidential_cues = true;
            }
            const kaDomainMap = [
                ['medical_science', 'scientific_medical', ['პაციენტ', 'უჯრედ', 'სისხლძარღვ', 'კლინიკ', 'ექიმ', 'შტამ', 'დიაგნოზ', 'ვირუს', 'საავადმყოფ']],
                ['legal_courtroom', 'formal_legal_dramatic', ['სასამართლო', 'მოსამართლ', 'განაჩენ', 'ბრალდებ', 'პროკურორ', 'ადვოკატ', 'საკან']],
                ['leadership_ethics_essay', 'philosophical_essay', ['ლიდერ', 'მსახურ', 'ინსტიტუტ', 'საზოგადოებ', 'წინდახედულებ', 'თანაგრძნობ', 'პასუხისმგებლობ', 'ეთიკ', 'მორალ', 'ნდობ']],
                ['historical_diplomatic', 'historical_diplomatic', ['მეფე', 'სამეფო', 'დედოფალ', 'ტახტ', 'ელჩ', 'ზავ', 'ქვეშევრდომ', 'თავად', 'სვეტიცხოველ', 'მცხეთ']],
                ['financial_nonfiction', 'analytical_nonfiction', ['კაპიტალ', 'აქციებ', 'მარჟ', 'ბაზარ', 'ბანკ', 'ინვესტიცი', 'შემოსავალ', 'ბიუჯეტ']],
            ];
            for (const [domK, regK, stems] of kaDomainMap) {
                const hits = stems.filter(st => text.includes(st)).length;
                if (hits >= 2) {
                    domInfo.domain = domK;
                    domInfo.register = regK;
                    break;
                }
            }
            const kaFamous = [
                ['თბილის', 'თბილისი', 'Tbilisi'],
                ['მცხეთ', 'მცხეთა', 'Mtskheta'],
                ['სვანეთ', 'სვანეთი', 'Svaneti'],
                ['სვეტიცხოველ', 'სვეტიცხოველი', 'Svetitskhoveli'],
                ['ვაჟა-ფშაველ', 'ვაჟა-ფშაველა', 'Vazha-Pshavela'],
                ['ვაჟა ფშაველ', 'ვაჟა-ფშაველა', 'Vazha-Pshavela'],
                ['შოთა რუსთაველ', 'შოთა რუსთაველი', 'Shota Rustaveli'],
                ['რუსთაველ', 'რუსთაველი', 'Rustaveli'],
                ['ვეფხისტყაოს', 'ვეფხისტყაოსანი', "The Knight in the Panther's Skin"],
                ['აკაკი წერეთელ', 'აკაკი წერეთელი', 'Akaki Tsereteli'],
                ['გალაკტიონ', 'გალაკტიონ ტაბიძე', 'Galaktion Tabidze'],
                ['ქუთაის', 'ქუთაისი', 'Kutaisi'],
                ['ბათუმ', 'ბათუმი', 'Batumi'],
                ['კახეთ', 'კახეთი', 'Kakheti'],
                ['ყაზბეგ', 'ყაზბეგი', 'Kazbegi'],
                ['თუშეთ', 'თუშეთი', 'Tusheti'],
                ['ხევსურეთ', 'ხევსურეთი', 'Khevsureti'],
                ['მტკვ', 'მტკვარი', 'Mtkvari'],
                ['ალაზ', 'ალაზანი', 'Alazani'],
                ['გელათ', 'გელათი', 'Gelati'],
                ['ვარძი', 'ვარძია', 'Vardzia'],
                ['დავით აღმაშენებ', 'დავით აღმაშენებელი', 'David the Builder'],
                ['თამარ მეფ', 'თამარ მეფე', 'Queen Tamar'],
                ['ერეკლე', 'ერეკლე II', 'Erekle II'],
                ['ფიროსმან', 'ფიროსმანი', 'Pirosmani'],
                ['ჭავჭავაძ', 'ილია ჭავჭავაძე', 'Ilia Chavchavadze'],
                ['საქართველო', 'საქართველო', 'Georgia'],
            ];
            const seenEn = new Set();
            for (const [stem, kaLbl, enLbl] of kaFamous) {
                if (text.includes(stem) && !seenEn.has(enLbl)) {
                    kaCanonicalNames.push([kaLbl, enLbl]);
                    seenEn.add(enLbl);
                }
            }
        }

        const domainGlossaryHits = [];
        if (src === 'en' && tgt === 'ka') {
            const seenDomTerms = new Set();
            for (const domKey of [domInfo.domain, domInfo.secondaryDomain]) {
                const gMap = NONFICTION_DOMAIN_GLOSSARY[domKey];
                if (!gMap) continue;
                const entries = Object.entries(gMap).sort((a, b) => (b[0].length - a[0].length) || a[0].localeCompare(b[0]));
                for (const [enT, kaT] of entries) {
                    if (seenDomTerms.has(enT)) continue;
                    let enPat;
                    if (enT.endsWith('y') && enT.length >= 3 && !'aeiou'.includes(enT[enT.length - 2])) {
                        enPat = new RegExp(`\\b${escapeRegex(enT.slice(0, -1))}(?:y|ies)\\b`, 'i');
                    } else {
                        enPat = new RegExp(`\\b${escapeRegex(enT)}(?:s|es)?\\b`, 'i');
                    }
                    if (enPat.test(text)) {
                        domainGlossaryHits.push([enT, kaT]);
                        seenDomTerms.add(enT);
                    }
                }
            }
        }

        const brief = {
            version: VERSION,
            sourceLang: src, source_lang: src,
            targetLang: tgt, target_lang: tgt,
            bookTitle: title, book_title: title,
            ...povInfo,
            ...domInfo,
            ...charInfo,
            domainGlossaryHits,
            domain_glossary_hits: domainGlossaryHits,
            polysemes,
            kaCanonicalNames,
            ka_canonical_names: kaCanonicalNames,
            characterGenders,
            character_genders: characterGenders,
        };
        const briefText = formatChapterContextBrief(brief);
        brief.briefText = briefText;
        brief.brief_text = briefText;
        return brief;
    }

    class RollingDiscourseMemory {
        constructor({ sourceLang = 'en', targetLang = 'ka', windowSize = 2 } = {}) {
            this.sourceLang = String(sourceLang || 'en').trim().toLowerCase().slice(0, 2);
            this.targetLang = String(targetLang || 'ka').trim().toLowerCase().slice(0, 2);
            this.windowSize = Math.max(1, Number(windowSize) || 2);
            this._pairs = [];
        }
        record(sourcePara, translatedPara) {
            const src = String(sourcePara || '').trim();
            const tgt = String(translatedPara || '').trim();
            if (!src || !tgt) return;
            if (/^[IVXLCDM]{1,6}\.?$/.test(src)) return;
            this._pairs.push([src, tgt]);
            if (this._pairs.length > this.windowSize) {
                this._pairs = this._pairs.slice(-this.windowSize);
            }
        }
        getLastPair() {
            return this._pairs.length ? this._pairs[this._pairs.length - 1] : null;
        }
        getHistory() {
            return this._pairs.slice();
        }
        reset() {
            this._pairs.length = 0;
        }
        static trimTail(text, maxChars) {
            const t = String(text || '').replace(/\s+/g, ' ').trim();
            if (t.length <= maxChars) return t;
            let cut = t.slice(-maxChars);
            const sp = cut.indexOf(' ');
            if (sp > 0 && sp < Math.floor(cut.length / 2)) cut = cut.slice(sp + 1);
            return '…' + cut.trim();
        }
        formatAnchor(maxSrcChars = 220, maxTgtChars = 260) {
            if (!this._pairs.length) return '';
            const [srcPrev, tgtPrev] = this._pairs[this._pairs.length - 1];
            const srcLbl = this.sourceLang.toUpperCase();
            const tgtLbl = this.targetLang.toUpperCase();
            return `[Previous ${srcLbl} -> ${tgtLbl} Anchor — reference only, do NOT translate or repeat]:\n${srcLbl}: ${RollingDiscourseMemory.trimTail(srcPrev, maxSrcChars)}\n${tgtLbl}: ${RollingDiscourseMemory.trimTail(tgtPrev, maxTgtChars)}`;
        }
    }

    function createRollingDiscourseMemory(options = {}) {
        return new RollingDiscourseMemory(options);
    }

    function splitChapterBriefAndAnchor(contextBefore) {
        const raw = String(contextBefore || '').trim();
        if (!raw) return { briefText: '', rest: '' };
        const m = raw.match(/\[Chapter Context Brief\][\s\S]*?\[\/Chapter Context Brief\]/i);
        if (!m) return { briefText: '', rest: raw };
        const briefText = m[0].trim();
        const rest = (raw.slice(0, m.index) + '\n' + raw.slice(m.index + m[0].length)).trim();
        return { briefText, rest };
    }

    function stemInText(stem, text) {
        if (!stem || !text) return false;
        return new RegExp(`(?<![ა-ჰ])${escapeRegex(stem)}`).test(String(text));
    }

    const SAFE_ORDER_SWAPS = [
        [/(?<![\u10A0-\u10FF])ლიგამ(?![ა-ჰ])/g, 'ორდენმა'],
        [/(?<![\u10A0-\u10FF])ლიგის(?![ა-ჰ])/g, 'ორდენის'],
        [/(?<![\u10A0-\u10FF])ლიგას(?![ა-ჰ])/g, 'ორდენს'],
        [/(?<![\u10A0-\u10FF])ლიგაში(?![ა-ჰ])/g, 'ორდენში'],
        [/(?<![\u10A0-\u10FF])ლიგით(?![ა-ჰ])/g, 'ორდენით'],
        [/(?<![\u10A0-\u10FF])ლიგად(?![ა-ჰ])/g, 'ორდენად'],
        [/(?<![\u10A0-\u10FF])ლიგა(?![ა-ჰ])/g, 'ორდენი'],
        [/(?<![\u10A0-\u10FF])ორდერმა(?![ა-ჰ])/g, 'ორდენმა'],
        [/(?<![\u10A0-\u10FF])ორდერის(?![ა-ჰ])/g, 'ორდენის'],
        [/(?<![\u10A0-\u10FF])ორდერს(?![ა-ჰ])/g, 'ორდენს'],
        [/(?<![\u10A0-\u10FF])ორდერში(?![ა-ჰ])/g, 'ორდენში'],
        [/(?<![\u10A0-\u10FF])ორდერით(?![ა-ჰ])/g, 'ორდენით'],
        [/(?<![\u10A0-\u10FF])ორდერად(?![ა-ჰ])/g, 'ორდენად'],
        [/(?<![\u10A0-\u10FF])ორდერი(?![ა-ჰ])/g, 'ორდენი'],
    ];
    const SAFE_SPEAKER_SWAPS = [
        [/(?<![\u10A0-\u10FF])დინამიკმა(?![ა-ჰ])/g, 'მომხსენებელმა'],
        [/(?<![\u10A0-\u10FF])დინამიკის(?![ა-ჰ])/g, 'მომხსენებლის'],
        [/(?<![\u10A0-\u10FF])დინამიკს(?![ა-ჰ])/g, 'მომხსენებელს'],
        [/(?<![\u10A0-\u10FF])დინამიკი(?![ა-ჰ])/g, 'მომხსენებელი'],
    ];
    const SAFE_CELL_SWAPS = [
        [/(?<![\u10A0-\u10FF])უჯრედ(ებ[ა-ჰ]*)(?![ა-ჰ])/g, 'საკნ$1'],
        [/(?<![\u10A0-\u10FF])უჯრედში(?![ა-ჰ])/g, 'საკანში'],
        [/(?<![\u10A0-\u10FF])უჯრედიდან(?![ა-ჰ])/g, 'საკნიდან'],
        [/(?<![\u10A0-\u10FF])უჯრედის(?![ა-ჰ])/g, 'საკნის'],
        [/(?<![\u10A0-\u10FF])უჯრედს(?![ა-ჰ])/g, 'საკანს'],
        [/(?<![\u10A0-\u10FF])უჯრედი(?![ა-ჰ])/g, 'საკანი'],
    ];
    const SAFE_MATCH_SWAPS = [
        [/(?<![\u10A0-\u10FF])მატჩ(ებ[ა-ჰ]*)(?![ა-ჰ])/g, 'ასანთ$1'],
        [/(?<![\u10A0-\u10FF])მატჩმა(?![ა-ჰ])/g, 'ასანთმა'],
        [/(?<![\u10A0-\u10FF])მატჩის(?![ა-ჰ])/g, 'ასანთის'],
        [/(?<![\u10A0-\u10FF])მატჩს(?![ა-ჰ])/g, 'ასანთს'],
        [/(?<![\u10A0-\u10FF])მატჩში(?![ა-ჰ])/g, 'ასანთში'],
        [/(?<![\u10A0-\u10FF])მატჩით(?![ა-ჰ])/g, 'ასანთით'],
        [/(?<![\u10A0-\u10FF])მატჩი(?![ა-ჰ])/g, 'ასანთი'],
    ];
    const SAFE_BAR_SWAPS = [
        [/(?<![\u10A0-\u10FF])ბარ(ებ[ა-ჰ]*)(?![ა-ჰ])/g, 'გისოს$1'],
        [/(?<![\u10A0-\u10FF])ბარის(?![ა-ჰ])/g, 'გისოსის'],
        [/(?<![\u10A0-\u10FF])ბარს(?![ა-ჰ])/g, 'გისოსს'],
        [/(?<![\u10A0-\u10FF])ბარზე(?![ა-ჰ])/g, 'გისოსზე'],
        [/(?<![\u10A0-\u10FF])ბარში(?![ა-ჰ])/g, 'გისოსში'],
        [/(?<![\u10A0-\u10FF])ბარით(?![ა-ჰ])/g, 'გისოსით'],
        [/(?<![\u10A0-\u10FF])ბარი(?![ა-ჰ])/g, 'გისოსი'],
    ];
    const SAFE_CURRENT_SWAPS = [
        [/(?<![\u10A0-\u10FF])დენმა(?![ა-ჰ])/g, 'დინებამ'],
        [/(?<![\u10A0-\u10FF])დენის(?![ა-ჰ])/g, 'დინების'],
        [/(?<![\u10A0-\u10FF])დენს(?![ა-ჰ])/g, 'დინებას'],
        [/(?<![\u10A0-\u10FF])დენში(?![ა-ჰ])/g, 'დინებაში'],
        [/(?<![\u10A0-\u10FF])დენით(?![ა-ჰ])/g, 'დინებით'],
        [/(?<![\u10A0-\u10FF])დენი(?![ა-ჰ])/g, 'დინება'],
    ];
    const SAFE_BOW_SWAPS = [
        [/(?<![\u10A0-\u10FF])მშვილდმა(?![ა-ჰ])/g, 'ცხვირმა'],
        [/(?<![\u10A0-\u10FF])მშვილდის(?![ა-ჰ])/g, 'ცხვირის'],
        [/(?<![\u10A0-\u10FF])მშვილდს(?![ა-ჰ])/g, 'ცხვირს'],
        [/(?<![\u10A0-\u10FF])მშვილდზე(?![ა-ჰ])/g, 'ცხვირზე'],
        [/(?<![\u10A0-\u10FF])მშვილდში(?![ა-ჰ])/g, 'ცხვირში'],
        [/(?<![\u10A0-\u10FF])მშვილდი(?![ა-ჰ])/g, 'ცხვირი'],
    ];
    const SAFE_COURT_SWAPS = [
        [/(?<![\u10A0-\u10FF])ეზოში(?![ა-ჰ])/g, 'სასამართლოში'],
        [/(?<![\u10A0-\u10FF])ეზოდან(?![ა-ჰ])/g, 'სასამართლოდან'],
        [/(?<![\u10A0-\u10FF])ეზოსთან(?![ა-ჰ])/g, 'სასამართლოსთან'],
        [/(?<![\u10A0-\u10FF])ეზოს(?![ა-ჰ])/g, 'სასამართლოს'],
        [/(?<![\u10A0-\u10FF])ეზო(?![ა-ჰ])/g, 'სასამართლო'],
    ];
    const SAFE_BIO_CELL_SWAPS = [
        [/(?<![\u10A0-\u10FF])საკნ(ებ[ა-ჰ]*)(?![ა-ჰ])/g, 'უჯრედ$1'],
        [/(?<![\u10A0-\u10FF])საკანში(?![ა-ჰ])/g, 'უჯრედში'],
        [/(?<![\u10A0-\u10FF])საკნიდან(?![ა-ჰ])/g, 'უჯრედიდან'],
        [/(?<![\u10A0-\u10FF])საკნის(?![ა-ჰ])/g, 'უჯრედის'],
        [/(?<![\u10A0-\u10FF])საკანს(?![ა-ჰ])/g, 'უჯრედს'],
        [/(?<![\u10A0-\u10FF])საკანმა(?![ა-ჰ])/g, 'უჯრედმა'],
        [/(?<![\u10A0-\u10FF])საკნით(?![ა-ჰ])/g, 'უჯრედით'],
        [/(?<![\u10A0-\u10FF])საკანი(?![ა-ჰ])/g, 'უჯრედი'],
    ];
    const SAFE_BLOOD_VESSEL_SWAPS = [
        [/(?<![\u10A0-\u10FF])ხომალდ(ებ[ა-ჰ]*)(?![ა-ჰ])/g, 'სისხლძარღვ$1'],
        [/(?<![\u10A0-\u10FF])ხომალდში(?![ა-ჰ])/g, 'სისხლძარღვში'],
        [/(?<![\u10A0-\u10FF])ხომალდიდან(?![ა-ჰ])/g, 'სისხლძარღვიდან'],
        [/(?<![\u10A0-\u10FF])ხომალდის(?![ა-ჰ])/g, 'სისხლძარღვის'],
        [/(?<![\u10A0-\u10FF])ხომალდს(?![ა-ჰ])/g, 'სისხლძარღვს'],
        [/(?<![\u10A0-\u10FF])ხომალდმა(?![ა-ჰ])/g, 'სისხლძარღვმა'],
        [/(?<![\u10A0-\u10FF])ხომალდით(?![ა-ჰ])/g, 'სისხლძარღვით'],
        [/(?<![\u10A0-\u10FF])ხომალდი(?![ა-ჰ])/g, 'სისხლძარღვი'],
        [/(?<![\u10A0-\u10FF])გემ(ებ[ა-ჰ]*)(?![ა-ჰ])/g, 'სისხლძარღვ$1'],
        [/(?<![\u10A0-\u10FF])გემში(?![ა-ჰ])/g, 'სისხლძარღვში'],
        [/(?<![\u10A0-\u10FF])გემიდან(?![ა-ჰ])/g, 'სისხლძარღვიდან'],
        [/(?<![\u10A0-\u10FF])გემის(?![ა-ჰ])/g, 'სისხლძარღვის'],
        [/(?<![\u10A0-\u10FF])გემს(?![ა-ჰ])/g, 'სისხლძარღვს'],
        [/(?<![\u10A0-\u10FF])გემმა(?![ა-ჰ])/g, 'სისხლძარღვმა'],
        [/(?<![\u10A0-\u10FF])გემით(?![ა-ჰ])/g, 'სისხლძარღვით'],
        [/(?<![\u10A0-\u10FF])გემი(?![ა-ჰ])/g, 'სისხლძარღვი'],
        [/(?<![\u10A0-\u10FF])ჭურჭლ(ებ[ა-ჰ]*)(?![ა-ჰ])/g, 'სისხლძარღვ$1'],
        [/(?<![\u10A0-\u10FF])ჭურჭელში(?![ა-ჰ])/g, 'სისხლძარღვში'],
        [/(?<![\u10A0-\u10FF])ჭურჭლიდან(?![ა-ჰ])/g, 'სისხლძარღვიდან'],
        [/(?<![\u10A0-\u10FF])ჭურჭლის(?![ა-ჰ])/g, 'სისხლძარღვის'],
        [/(?<![\u10A0-\u10FF])ჭურჭელს(?![ა-ჰ])/g, 'სისხლძარღვს'],
        [/(?<![\u10A0-\u10FF])ჭურჭელმა(?![ა-ჰ])/g, 'სისხლძარღვმა'],
        [/(?<![\u10A0-\u10FF])ჭურჭლით(?![ა-ჰ])/g, 'სისხლძარღვით'],
        [/(?<![\u10A0-\u10FF])ჭურჭელი(?![ა-ჰ])/g, 'სისხლძარღვი'],
    ];
    const SAFE_ROYAL_COURT_SWAPS = [
        [/(?<![\u10A0-\u10FF])სასამართლოში(?![ა-ჰ])/g, 'სამეფო კარზე'],
        [/(?<![\u10A0-\u10FF])სასამართლოდან(?![ა-ჰ])/g, 'სამეფო კარიდან'],
        [/(?<![\u10A0-\u10FF])სასამართლოსთან(?![ა-ჰ])/g, 'სამეფო კართან'],
        [/(?<![\u10A0-\u10FF])სასამართლოს(?![ა-ჰ])/g, 'სამეფო კარის'],
        [/(?<![\u10A0-\u10FF])სასამართლო(?![ა-ჰ])/g, 'სამეფო კარი'],
    ];
    const SAFE_LEGAL_COUNT_SWAPS = [
        [/(?<![\u10A0-\u10FF])(?:პირველმა\s+გრაფმა|პირველი\s+გრაფი)(?![ა-ჰ])/g, 'ბრალდების პირველი პუნქტი'],
        [/(?<![\u10A0-\u10FF])(?:მეორე\s+გრაფმა|მეორე\s+გრაფი)(?![ა-ჰ])/g, 'ბრალდების მეორე პუნქტი'],
        [/(?<![\u10A0-\u10FF])(?:მესამე\s+გრაფმა|მესამე\s+გრაფი)(?![ა-ჰ])/g, 'ბრალდების მესამე პუნქტი'],
        [/(?<![\u10A0-\u10FF])(?:მეოთხე\s+გრაფმა|მეოთხე\s+გრაფი)(?![ა-ჰ])/g, 'ბრალდების მეოთხე პუნქტი'],
        [/(?<![\u10A0-\u10FF])(?:მეხუთე\s+გრაფმა|მეხუთე\s+გრაფი)(?![ა-ჰ])/g, 'ბრალდების მეხუთე პუნქტი'],
        [/(?<![\u10A0-\u10FF])პირველი\s+გრაფის(?![ა-ჰ])/g, 'ბრალდების პირველი პუნქტის'],
        [/(?<![\u10A0-\u10FF])მეორე\s+გრაფის(?![ა-ჰ])/g, 'ბრალდების მეორე პუნქტის'],
        [/(?<![\u10A0-\u10FF])მესამე\s+გრაფის(?![ა-ჰ])/g, 'ბრალდების მესამე პუნქტის'],
    ];
    const SAFE_PARTY_GROUP_SWAPS = [
        [/(?<![\u10A0-\u10FF])წვეულებისთვის(?![ა-ჰ])/g, 'ჯგუფისთვის'],
        [/(?<![\u10A0-\u10FF])წვეულებიდან(?![ა-ჰ])/g, 'ჯგუფიდან'],
        [/(?<![\u10A0-\u10FF])წვეულებაში(?![ა-ჰ])/g, 'ჯგუფში'],
        [/(?<![\u10A0-\u10FF])წვეულებაზე(?![ა-ჰ])/g, 'ჯგუფზე'],
        [/(?<![\u10A0-\u10FF])წვეულებამ(?![ა-ჰ])/g, 'ჯგუფმა'],
        [/(?<![\u10A0-\u10FF])წვეულებას(?![ა-ჰ])/g, 'ჯგუფს'],
        [/(?<![\u10A0-\u10FF])წვეულების(?![ა-ჰ])/g, 'ჯგუფის'],
        [/(?<![\u10A0-\u10FF])წვეულებით(?![ა-ჰ])/g, 'ჯგუფით'],
        [/(?<![\u10A0-\u10FF])წვეულება(?![ა-ჰ])/g, 'ჯგუფი'],
        [/(?<![\u10A0-\u10FF])ერთ-ერთი\s+პარტი(?:ა|ის|ას)?(?![ა-ჰ])/g, 'ჯგუფის ერთ-ერთი წევრი'],
    ];

    function applySwapTable(text, swaps) {
        let out = String(text || '');
        let changed = false;
        for (const [pat, repl] of swaps) {
            const next = out.replace(pat, repl);
            if (next !== out) { out = next; changed = true; }
        }
        return { text: out, changed };
    }

    function extractKaStem(word) {
        const w = String(word || '').trim();
        return (w.length >= 5 && /[იაეოუ]$/.test(w)) ? w.slice(0, -1) : w;
    }

    function normalizeGlossaryPairs(bookGlossary) {
        const pairs = [];
        if (Array.isArray(bookGlossary)) {
            for (const item of bookGlossary) {
                if (item && typeof item === 'object' && item.en && item.ka) {
                    pairs.push([String(item.en).trim(), String(item.ka).trim()]);
                }
            }
        } else if (bookGlossary && typeof bookGlossary === 'object') {
            const srcMap = (bookGlossary.mappings && typeof bookGlossary.mappings === 'object') ? bookGlossary.mappings : bookGlossary;
            for (const [k, v] of Object.entries(srcMap)) {
                if (typeof k === 'string' && typeof v === 'string' && k.trim().length >= 2 && v.trim().length >= 2 && !['title', 'tone', 'engine', 'target_lang'].includes(k)) {
                    pairs.push([k.trim(), v.trim()]);
                }
            }
        }
        return pairs;
    }

    function auditChapterCohesion(sourceParagraphs, translatedParagraphs, { chapterBrief = null, bookGlossary = null, targetLang = 'ka', autoUnify = false } = {}) {
        const srcParas = Array.isArray(sourceParagraphs) ? sourceParagraphs.map(p => String(p || '')) : [];
        const trParas = Array.isArray(translatedParagraphs) ? translatedParagraphs.map(p => String(p || '')) : [];
        const n = Math.min(srcParas.length, trParas.length);
        const unified = trParas.slice();

        if (!n || String(targetLang || 'ka').toLowerCase().slice(0, 2) !== 'ka') {
            return { cohesive: true, score: 100, issues: [], unifiedParagraphs: unified, unified_paragraphs: unified, autoUnifiedCount: 0, auto_unified_count: 0, entityUsage: {} };
        }

        const brief = (chapterBrief && typeof chapterBrief === 'object' && Array.isArray(chapterBrief.polysemes))
            ? chapterBrief
            : buildChapterContextBrief(srcParas.slice(0, n).join('\n\n'), 'en', 'ka', '', bookGlossary);

        const issues = [];
        let autoUnifiedCount = 0;
        const entityUsage = {};

        // 1. Book glossary & learned BookTranslationMemory entity consistency across all paragraphs
        const glossaryPairs = normalizeGlossaryPairs(bookGlossary).sort((a, b) => (b[0].length - a[0].length) || a[0].localeCompare(b[0]));
        for (const [enTerm, kaTerm] of glossaryPairs.slice(0, 24)) {
            const kaTokens = kaTerm.match(/[ა-ჰ]{3,}/g) || [];
            if (!kaTokens.length) continue;
            const kaStems = kaTokens.map(extractKaStem);
            const enRe = new RegExp(`\\b${escapeRegex(enTerm)}(?:s|'s|’s)?\\b`, 'i');
            const isMultiKaEntity = (
                kaStems.length === 2
                && (
                    decomposeCompoundEnTerm(enTerm) !== null
                    || (enTerm.split(/\s+/).length === 2 && enTerm.split(/\s+/).every(p => /^[A-Z]/.test(p)))
                )
            );
            const usage = {};
            for (let idx = 0; idx < n; idx++) {
                if (!enRe.test(srcParas[idx])) continue;
                const cand = unified[idx];
                const matched = isMultiKaEntity
                    ? kaStems.every(st => stemInText(st, cand))
                    : kaStems.some(st => stemInText(st, cand));
                if (matched) {
                    if (autoUnify && (isMultiKaEntity || decomposeCompoundEnTerm(enTerm) !== null)) {
                        const uRes = unifyGeorgianEntityTerm(srcParas[idx], cand, enTerm, kaTerm);
                        if (uRes.changed) { unified[idx] = uRes.text; autoUnifiedCount++; }
                    }
                    usage[kaTerm] = (usage[kaTerm] || 0) + 1;
                } else {
                    let autoFixed = false;
                    if (autoUnify && ['the order', 'order'].includes(enTerm.toLowerCase()) && kaTerm.includes('ორდენ') && !/\bleague\b/i.test(srcParas[idx])) {
                        const res = applySwapTable(cand, SAFE_ORDER_SWAPS);
                        if (res.changed) { unified[idx] = res.text; autoFixed = true; autoUnifiedCount++; }
                    } else if (autoUnify && ['the speaker', 'speaker'].includes(enTerm.toLowerCase()) && kaTerm.includes('მომხსენებ') && !/\b(?:radio|audio|loudspeaker)\b/i.test(srcParas[idx])) {
                        const res = applySwapTable(cand, SAFE_SPEAKER_SWAPS);
                        if (res.changed) { unified[idx] = res.text; autoFixed = true; autoUnifiedCount++; }
                    } else if (autoUnify) {
                        const uRes = unifyGeorgianEntityTerm(srcParas[idx], cand, enTerm, kaTerm);
                        if (uRes.changed) { unified[idx] = uRes.text; autoFixed = true; autoUnifiedCount++; }
                    }
                    issues.push({
                        paragraphIndex: idx, paragraph_index: idx,
                        severity: autoFixed ? 'minor' : 'major',
                        rule: 'glossary_cohesion_drift',
                        term: enTerm, expected: kaTerm, found: '',
                        message: `Paragraph ${idx + 1}: glossary term "${enTerm}" drifted from "${kaTerm}".`,
                        fix: `Use "${kaTerm}" (appropriately declined in Georgian) consistently for "${enTerm}".`,
                        autoFixed, auto_fixed: autoFixed,
                    });
                }
            }
            if (Object.keys(usage).length) entityUsage[enTerm] = usage;
        }

        // 2. Cross-paragraph "the Order" flip check ("ორდენი" vs "ლიგა" / "ორდერი")
        const orderIdxs = [];
        for (let i = 0; i < n; i++) if (/\b[Tt]he\s+Order\b/.test(srcParas[i])) orderIdxs.push(i);
        if (orderIdxs.length >= 2) {
            const ordenHits = orderIdxs.filter(i => stemInText('ორდენ', unified[i]));
            const driftHits = orderIdxs.filter(i => (stemInText('ლიგ', unified[i]) || stemInText('ორდერ', unified[i])) && !stemInText('ორდენ', unified[i]) && !/\bleague\b|\bwarrant\b/i.test(srcParas[i]));
            entityUsage['the Order'] = { 'ორდენი': ordenHits.length, drift: driftHits.length };
            if (ordenHits.length && driftHits.length) {
                for (const idx of driftHits) {
                    let autoFixed = false;
                    const foundLabel = stemInText('ორდერ', unified[idx]) ? 'ორდერი' : 'ლიგა';
                    if (autoUnify) {
                        const res = applySwapTable(unified[idx], SAFE_ORDER_SWAPS);
                        if (res.changed) { unified[idx] = res.text; autoFixed = true; autoUnifiedCount++; }
                    }
                    if (!issues.some(it => it.paragraphIndex === idx && it.term.toLowerCase() === 'the order')) {
                        issues.push({
                            paragraphIndex: idx, paragraph_index: idx,
                            severity: autoFixed ? 'minor' : 'major',
                            rule: 'polyseme_drift',
                            term: 'the Order', expected: 'ორდენი', found: foundLabel,
                            message: `Paragraph ${idx + 1}: "the Order" flipped to "${foundLabel}" (earlier paragraphs used "ორდენი").`,
                            fix: 'Unify "the Order" consistently as "ორდენი" across the chapter.',
                            autoFixed, auto_fixed: autoFixed,
                        });
                    }
                }
            }
        }

        const localEvidence = [];
        // 3. Disambiguated polyseme sense drift check (with word-start boundary & dual-sense contrast guard)
        for (const poly of (brief.polysemes || [])) {
            const entry = POLYSEME_LEXICON[poly.lemma];
            if (!entry || !Array.isArray(poly.competingSenses) || !poly.competingSenses.length) continue;
            const expectedStems = poly.kaStems || [];
            const contrastInfo = poly.contrast;
            const contrastStems = (contrastInfo && Array.isArray(contrastInfo.kaStems)) ? contrastInfo.kaStems : [];
            for (let idx = 0; idx < n; idx++) {
                const pSrc = srcParas[idx];
                if (!countMatches(pSrc, entry.pattern)) continue;
                const evidence = localEvidence[idx] ||= localSenses(pSrc);
                if (evidence.has(poly.lemma) && evidence.get(poly.lemma) !== poly.ka) continue;
                const pTr = unified[idx];
                if (expectedStems.some(st => stemInText(st, pTr))) continue;
                if (contrastStems.length && contrastStems.some(st => stemInText(st, pTr))) {
                    const contrastComp = poly.competingSenses.find(c => c.senseId === contrastInfo.senseId);
                    if (contrastComp && scorePolysemeSense(pSrc, contrastComp, poly.lemma) >= 2) continue;
                }
                for (const comp of poly.competingSenses) {
                    const foundStem = (comp.kaStems || []).find(st => stemInText(st, pTr));
                    if (!foundStem) continue;
                    const localCompScore = scorePolysemeSense(pSrc, comp, poly.lemma);
                    if (localCompScore >= 2) continue;
                    let autoFixed = false;
                    if (autoUnify) {
                        if (poly.lemma === 'cell' && poly.senseId === 'prison_cell' && foundStem === 'უჯრედ') {
                            const res = applySwapTable(pTr, SAFE_CELL_SWAPS);
                            if (res.changed) { unified[idx] = res.text; autoFixed = true; autoUnifiedCount++; }
                        } else if (poly.lemma === 'speaker' && poly.senseId === 'orator_speaker' && foundStem === 'დინამიკ') {
                            const res = applySwapTable(pTr, SAFE_SPEAKER_SWAPS);
                            if (res.changed) { unified[idx] = res.text; autoFixed = true; autoUnifiedCount++; }
                        } else if (poly.lemma === 'match' && poly.senseId === 'fire_match' && foundStem === 'მატჩ') {
                            const res = applySwapTable(pTr, SAFE_MATCH_SWAPS);
                            if (res.changed) { unified[idx] = res.text; autoFixed = true; autoUnifiedCount++; }
                        } else if (poly.lemma === 'bar' && poly.senseId === 'iron_bar' && foundStem === 'ბარ') {
                            const res = applySwapTable(pTr, SAFE_BAR_SWAPS);
                            if (res.changed) { unified[idx] = res.text; autoFixed = true; autoUnifiedCount++; }
                        } else if (poly.lemma === 'current' && poly.senseId === 'water_current' && foundStem === 'დენ') {
                            const res = applySwapTable(pTr, SAFE_CURRENT_SWAPS);
                            if (res.changed) { unified[idx] = res.text; autoFixed = true; autoUnifiedCount++; }
                        } else if (poly.lemma === 'bow' && poly.senseId === 'ship_bow' && foundStem === 'მშვილდ' && !/\barrow\b/i.test(pSrc)) {
                            const res = applySwapTable(pTr, SAFE_BOW_SWAPS);
                            if (res.changed) { unified[idx] = res.text; autoFixed = true; autoUnifiedCount++; }
                        } else if (poly.lemma === 'court' && poly.senseId === 'courtroom_legal' && foundStem === 'ეზო' && !/\b(?:yard|courtyard)\b/i.test(pSrc)) {
                            const res = applySwapTable(pTr, SAFE_COURT_SWAPS);
                            if (res.changed) { unified[idx] = res.text; autoFixed = true; autoUnifiedCount++; }
                        } else if (poly.lemma === 'cell' && poly.senseId === 'bio_cell' && (foundStem === 'საკან' || foundStem === 'საკნ') && !/\b(?:prison|jail|dungeon|warden|inmate)\b/i.test(pSrc)) {
                            const res = applySwapTable(pTr, SAFE_BIO_CELL_SWAPS);
                            if (res.changed) { unified[idx] = res.text; autoFixed = true; autoUnifiedCount++; }
                        } else if (poly.lemma === 'vessel' && poly.senseId === 'blood_vessel' && ['ხომალდ', 'გემ', 'ჭურჭელ', 'ჭურჭლ'].includes(foundStem) && !/\b(?:ship|boat|barge|sail|harbor|harbour|sea|captain|crew|clay|jar|pot|cup)\b/i.test(pSrc)) {
                            const res = applySwapTable(pTr, SAFE_BLOOD_VESSEL_SWAPS);
                            if (res.changed) { unified[idx] = res.text; autoFixed = true; autoUnifiedCount++; }
                        } else if (poly.lemma === 'court' && poly.senseId === 'royal_court' && foundStem === 'სასამართლო' && !/\b(?:judge|magistrate|jury|verdict|prosecutor|defendant|lawsuit)\b/i.test(pSrc)) {
                            const res = applySwapTable(pTr, SAFE_ROYAL_COURT_SWAPS);
                            if (res.changed) { unified[idx] = res.text; autoFixed = true; autoUnifiedCount++; }
                        } else if (poly.lemma === 'count' && poly.senseId === 'legal_count' && foundStem === 'გრაფ' && !/\bCount\s+[A-Z][a-z]+\b/.test(pSrc)) {
                            const res = applySwapTable(pTr, SAFE_LEGAL_COUNT_SWAPS);
                            if (res.changed) { unified[idx] = res.text; autoFixed = true; autoUnifiedCount++; }
                        } else if (poly.lemma === 'party' && poly.senseId === 'traveling_group' && (foundStem === 'წვეულებ' || foundStem === 'პარტი') && !/\b(?:birthday|wedding|dinner\s+party|election|parliament|political\s+party)\b/i.test(pSrc)) {
                            const res = applySwapTable(pTr, SAFE_PARTY_GROUP_SWAPS);
                            if (res.changed) { unified[idx] = res.text; autoFixed = true; autoUnifiedCount++; }
                        }
                    }
                    issues.push({
                        paragraphIndex: idx, paragraph_index: idx,
                        severity: autoFixed ? 'minor' : 'major',
                        rule: 'polyseme_drift',
                        term: poly.lemma, expected: poly.ka, found: comp.ka,
                        message: `Paragraph ${idx + 1}: "${poly.lemma}" rendered with competing sense "${comp.ka}" instead of chapter-locked "${poly.ka}".`,
                        fix: `Render "${poly.lemma}" as "${poly.ka}" matching the chapter context.`,
                        autoFixed, auto_fixed: autoFixed,
                    });
                    break;
                }
            }
        }

        // 4. Recurring proper name Latin leak check
        const tracked = [...(brief.allcapsNames || []), ...((brief.characters || []).map(c => c?.name).filter(nm => nm && !nm.toLowerCase().startsWith('the ')))];
        const seen = new Set();
        for (const fullName of tracked.slice(0, 8)) {
            const parts = String(fullName).split(/\s+/).filter(p => p.length >= 3 && !NAME_STOPWORDS.has(p.toLowerCase()) && !/^[A-Z]\.$/.test(p));
            if (!parts.length) continue;
            const surname = parts[parts.length - 1];
            if (seen.has(surname.toLowerCase())) continue;
            seen.add(surname.toLowerCase());
            const nameRe = new RegExp(`\\b${escapeRegex(surname)}\\b`, 'i');
            for (let idx = 0; idx < n; idx++) {
                if (nameRe.test(srcParas[idx]) && nameRe.test(unified[idx])) {
                    issues.push({
                        paragraphIndex: idx, paragraph_index: idx,
                        severity: 'major',
                        rule: 'entity_name_drift',
                        term: fullName, expected: `Georgian transliteration of ${fullName}`, found: surname,
                        message: `Paragraph ${idx + 1}: proper name "${surname}" left in Latin script instead of Georgian transliteration.`,
                        fix: `Transliterate "${fullName}" phonetically into Georgian consistently across every paragraph.`,
                        autoFixed: false, auto_fixed: false,
                    });
                }
            }
        }

        const unresolvedMajor = issues.filter(i => i.severity === 'major' && !i.autoFixed).length;
        const unresolvedMinor = issues.filter(i => i.severity === 'minor' && !i.autoFixed).length;
        const score = Math.max(0, 100 - unresolvedMajor * 18 - unresolvedMinor * 5);
        return {
            cohesive: unresolvedMajor === 0,
            score,
            issues,
            unifiedParagraphs: unified,
            unified_paragraphs: unified,
            autoUnifiedCount,
            auto_unified_count: autoUnifiedCount,
            entityUsage,
            entity_usage: entityUsage,
        };
    }

    // ── Cross-Chapter Bilingual Entity & Compound-Term Lock Engine (Python parity) ──
    const ENTITY_EXTRACT_STOPWORDS = new Set([
        'the', 'this', 'that', 'these', 'those', 'there', 'their', 'they', 'them', 'then',
        'when', 'where', 'what', 'which', 'while', 'with', 'without', 'within', 'would',
        'could', 'should', 'about', 'above', 'after', 'again', 'against', 'almost', 'along',
        'already', 'also', 'although', 'always', 'among', 'another', 'because', 'before',
        'behind', 'below', 'between', 'beyond', 'chapter', 'section', 'part', 'book',
        'prologue', 'epilogue', 'introduction', 'preface', 'foreword', 'conclusion', 'page',
        'however', 'therefore', 'moreover', 'furthermore', 'meanwhile', 'instead', 'perhaps',
        'every', 'everyone', 'everything', 'nothing', 'something', 'someone', 'anyone',
        'first', 'second', 'third', 'many', 'most', 'much', 'more', 'some', 'such', 'only',
        'other', 'others', 'even', 'still', 'never', 'ever', 'just', 'very', 'here', 'from',
        'into', 'onto', 'over', 'under', 'through', 'during', 'until', 'since', 'though',
        'once', 'later', 'soon', 'suddenly', 'finally', 'eventually', 'yet', 'but', 'and',
        'for', 'nor', 'not', 'all', 'both', 'each', 'few', 'her', 'his', 'its', 'our',
        'she', 'him', 'you', 'your', 'who', 'whom', 'whose', 'why', 'how', 'one', 'two',
        'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'next', 'last',
        'new', 'old', 'great', 'little', 'long', 'good', 'high', 'small', 'large', 'dark',
        'light', 'cold', 'warm', 'deep', 'true', 'full', 'free', 'open', 'early', 'late',
        'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday',
        'january', 'february', 'march', 'april', 'june', 'july', 'august', 'september',
        'october', 'november', 'december', 'king', 'queen', 'lord', 'lady', 'master',
        'captain', 'doctor', 'professor', 'father', 'mother', 'brother', 'sister',
        'morning', 'evening', 'night', 'winter', 'spring', 'summer', 'autumn',
    ]);

    const KA_COMMON_NON_ENTITY_WORDS = new Set([
        'და', 'რომ', 'არის', 'იყო', 'იყვნენ', 'მაგრამ', 'თუმცა', 'რადგან', 'ხოლო', 'როცა',
        'როდესაც', 'სადაც', 'ვინც', 'რაც', 'რომელიც', 'რომელმაც', 'რომელსაც', 'მისი',
        'თავისი', 'თავის', 'მათი', 'ჩემი', 'შენი', 'ჩვენი', 'თქვენი', 'ყველა', 'ყველას',
        'ერთი', 'ორი', 'სამი', 'მეორე', 'პირველი', 'შემდეგ', 'ბოლოს', 'უკვე', 'ისევ',
        'კვლავ', 'მხოლოდ', 'ძალიან', 'უფრო', 'სწორედ', 'თითქმის', 'ალბათ', 'თურმე',
        'უთხრა', 'თქვა', 'ჰკითხა', 'უპასუხა', 'გაიგო', 'დაინახა', 'მიხვდა', 'ფიქრობდა',
        'იცოდა', 'შეძლო', 'დაიწყო', 'გააგრძელა', 'წავიდა', 'მოვიდა', 'დაბრუნდა',
        'შევიდა', 'გავიდა', 'დადგა', 'დაჯდა', 'იდგა', 'იჯდა', 'ჰქონდა', 'აქვს', 'ჰყავს',
        'ჰყავდა', 'სურდა', 'უნდა', 'შეიძლება', 'ადამიანი', 'ხალხი', 'ქალაქი', 'სახლი',
        'დრო', 'დღე', 'ღამე', 'დილით', 'საღამოს', 'წელი', 'გზა', 'ხელი', 'თვალი',
        'გული', 'სული', 'სიტყვა', 'საქმე', 'წიგნი', 'სამყარო', 'ქვეყანა', 'ცხოვრება',
    ]);

    const EN_COMPOUND_PREFIX_KA_STEMS = {
        glass: ['შუშ', 'მინ', 'ბროლ'],
        crystal: ['ბროლ', 'კრისტალ', 'შუშ'],
        star: ['ვარსკვლავ'],
        sun: ['მზ'],
        moon: ['მთვარ'],
        shadow: ['ჩრდილ'],
        night: ['ღამ'],
        light: ['სინათლ', 'ნათელ', 'შუქ'],
        dark: ['ბნელ', 'სიბნელ'],
        fire: ['ცეცხლ'],
        flame: ['ალ', 'ცეცხლ'],
        frost: ['ყინულ', 'სუსხ', 'თრთვილ'],
        ice: ['ყინულ'],
        storm: ['ქარიშხალ', 'ქარიშხლ', 'შტორმ', 'გრიგალ'],
        wind: ['ქარ'],
        stone: ['ქვ'],
        iron: ['რკინ'],
        steel: ['ფოლად'],
        silver: ['ვერცხლ'],
        gold: ['ოქრო'],
        golden: ['ოქრო'],
        bronze: ['ბრინჯაო'],
        copper: ['სპილენძ'],
        brass: ['თითბრ', 'სპილენძ'],
        blood: ['სისხლ'],
        soul: ['სულ'],
        spirit: ['სულ'],
        dream: ['სიზმარ', 'სიზმრ', 'ოცნებ'],
        mind: ['გონებ', 'აზრ'],
        ash: ['ფერფლ'],
        ashen: ['ფერფლ', 'ნაცრ'],
        void: ['სიცარიელ'],
        time: ['დრო'],
        clock: ['საათ'],
        clockwork: ['საათ', 'მექანიზმ'],
        sky: ['ც', 'ზეც'],
        sea: ['ზღვ'],
        river: ['მდინარ'],
        mountain: ['მთ'],
        forest: ['ტყ'],
        amber: ['ქარვ'],
        crimson: ['ალისფერ', 'მეწამულ'],
        obsidian: ['ობსიდიან'],
        emerald: ['ზურმუხტ'],
        sapphire: ['საფირონ'],
        ruby: ['ლალ'],
        silk: ['აბრეშუმ'],
        velvet: ['ხავერდ'],
        truth: ['ჭეშმარიტებ', 'სიმართლ'],
        lore: ['ცოდნ', 'სიბრძნ', 'გადმოცემ'],
        oath: ['ფიც'],
        spell: ['შელოცვ', 'ჯადო'],
        gate: ['კარიბჭ', 'ჭიშკარ'],
        book: ['წიგნ'],
        chronicle: ['ქრონიკ', 'მატიან'],
    };

    const EN_COMPOUND_HEAD_KA_STEMS = {
        weaver: ['მქსოვ', 'ქსოვ', 'მეფეიქრ', 'ფეიქარ', 'ფეიქრ', 'მწარმოებ', 'ხელოსან', 'ხელოსნ', 'ოსტატ'],
        keeper: ['მცველ', 'დამცველ', 'შემნახველ', 'მფარველ'],
        maker: ['მკეთებელ', 'მწარმოებელ', 'ოსტატ', 'შემქმნელ', 'ხელოსან', 'ხელოსნ'],
        smith: ['მჭედელ', 'მჭედლ'],
        wright: ['ოსტატ', 'მშენებელ', 'ხელოსან', 'ხელოსნ'],
        forge: ['სამჭედლო', 'ქურ', 'სახელოსნო'],
        spire: ['შპილ', 'კოშკ', 'წვეტ'],
        tower: ['კოშკ'],
        citadel: ['ციტადელ', 'ციხესიმაგრ'],
        gate: ['კარიბჭ', 'ჭიშკარ'],
        bridge: ['ხიდ'],
        crown: ['გვირგვინ'],
        blade: ['მახვილ', 'ხმალ', 'ხმლ', 'პირ'],
        sword: ['ხმალ', 'ხმლ', 'მახვილ'],
        guild: ['გილდი', 'ამქარ', 'ამქრ'],
        order: ['ორდენ'],
        vale: ['ხეობ', 'ველ'],
        valley: ['ხეობ', 'ველ'],
        haven: ['ნავსაყუდელ', 'თავშესაფარ', 'თავშესაფრ'],
        walker: ['მავალ', 'მსვლელ', 'მგზავრ'],
        runner: ['მორბენალ', 'მსრბოლ'],
        caller: ['მომხმობ', 'მხმობელ'],
        singer: ['მომღერალ', 'მგალობელ'],
        speaker: ['მომხსენებელ', 'მთქმელ', 'მქადაგებელ'],
        binder: ['მკვრელ', 'შემკვრელ', 'ამკინძავ'],
        breaker: ['გამტეხ', 'დამრღვევ', 'მმუსვრელ'],
        seeker: ['მაძიებელ'],
        hunter: ['მონადირ'],
        guard: ['მცველ', 'გუშაგ'],
        warden: ['მცველ', 'ზედამხედველ', 'გუშაგ'],
        master: ['ოსტატ', 'მბრძანებელ', 'ბატონ'],
        lord: ['მბრძანებელ', 'ბატონ', 'უფალ'],
        heart: ['გულ'],
        born: ['შობილ'],
        bound: ['შეკრულ', 'მიჯაჭვულ'],
        shaper: ['მძერწავ', 'შემქმნელ', 'ოსტატ'],
        mender: ['შემკეთებელ', 'მკურნალ'],
        crafter: ['ოსტატ', 'ხელოსან', 'ხელოსნ', 'შემქმნელ'],
    };

    const KA_CASE_SUFFIX_TAGS = [
        ['ებისთვის', 'pl_for'], ['ებიდან', 'pl_from'], ['ებთან', 'pl_with'],
        ['ებამდე', 'pl_to'], ['ებში', 'pl_in'], ['ებზე', 'pl_on'],
        ['ებმა', 'pl_erg'], ['ებისა', 'pl_gen'], ['ების', 'pl_gen'],
        ['ებითა', 'pl_ins'], ['ებით', 'pl_ins'], ['ებსა', 'pl_dat'],
        ['ებს', 'pl_dat'], ['ები', 'pl_nom'], ['ისთვის', 'for'],
        ['ისკენ', 'toward'], ['იდან', 'from'], ['სთვის', 'for'],
        ['სთან', 'with'], ['ამდე', 'to'], ['დან', 'from'],
        ['თან', 'with'], ['ში', 'in'], ['ზე', 'on'],
        ['მა', 'erg'], ['ისა', 'gen'], ['ის', 'gen'],
        ['ითა', 'ins'], ['ით', 'ins'], ['თი', 'ins'],
        ['ად', 'adv'], ['სა', 'dat'], ['ს', 'dat'], ['ი', 'nom'],
    ];

    function stripKaCaseSuffix(word) {
        const w = String(word || '').trim();
        if (w.length < 3) return [w, 'nom'];
        for (const [suf, tag] of KA_CASE_SUFFIX_TAGS) {
            if (w.endsWith(suf) && w.length - suf.length >= 2) {
                return [w.slice(0, -suf.length), tag];
            }
        }
        if (w.endsWith('მ') && w.length >= 4 && 'აეოუ'.includes(w[w.length - 2])) {
            return [w.slice(0, -1), 'erg'];
        }
        return [w, 'nom'];
    }

    function normalizeKaWordToNominative(word, enHint = '') {
        const w = String(word || '').trim();
        if (w.length < 3) return w;
        // Guard foreign names whose stem naturally ends in -შ/-ზ/-სა (e.g. Kirsch -> კირში, Lisa -> ლისა)
        // so nominative endings are never mistaken for locative '-ში'/'-ზე' or emphatic dative '-სა'.
        if (enHint && w.length >= 4 && (w.endsWith('ში') || w.endsWith('ზე') || w.endsWith('სა'))) {
            const [strippedStem] = stripKaCaseSuffix(w);
            const nomStem = w.endsWith('ი') ? w.slice(0, -1) : w;
            const enPhon = enTokenToKaPhonetic(enHint);
            if (enPhon.length >= 2) {
                const simNom = levenshteinSim(enPhon, foldKaPhonetic(nomStem));
                const simStripped = levenshteinSim(enPhon, foldKaPhonetic(strippedStem));
                if (simNom > simStripped) return w;
            }
        }
        for (const suf of ['სთვის', 'სთან', 'დან', 'ში', 'ზე', 'თი', 'მ', 'ს']) {
            if (w.endsWith(suf) && w.length - suf.length >= 3 && 'აეოუ'.includes(w[w.length - suf.length - 1])) {
                return w.slice(0, -suf.length);
            }
        }
        const [stem, tag] = stripKaCaseSuffix(w);
        if (tag === 'nom') return w;
        if (stem && 'აეოუ'.includes(stem[stem.length - 1])) return stem;
        return stem ? (stem + 'ი') : w;
    }

    function inflectGeorgianLemma(canonicalLemma, caseTag) {
        const clean = String(canonicalLemma || '').trim();
        if (!clean) return '';
        const parts = clean.split(/\s+/);
        const prefix = parts.slice(0, -1).join(' ');
        const last = parts[parts.length - 1];
        const tag = caseTag || 'nom';
        let inflected = last;

        if (last.endsWith('ი') && last.length >= 3) {
            const stem = last.slice(0, -1);
            const table = {
                nom: stem + 'ი', erg: stem + 'მა', dat: stem + 'ს', gen: stem + 'ის',
                ins: stem + 'ით', adv: stem + 'ად', in: stem + 'ში', on: stem + 'ზე',
                with: stem + 'თან', from: stem + 'იდან', for: stem + 'ისთვის',
                toward: stem + 'ისკენ', to: stem + 'ამდე',
                pl_nom: stem + 'ები', pl_erg: stem + 'ებმა', pl_dat: stem + 'ებს',
                pl_gen: stem + 'ების', pl_ins: stem + 'ებით', pl_in: stem + 'ებში',
                pl_on: stem + 'ებზე', pl_with: stem + 'ებთან', pl_from: stem + 'ებიდან',
                pl_for: stem + 'ებისთვის', pl_to: stem + 'ებამდე',
            };
            inflected = table[tag] || last;
        } else if (last.endsWith('ა') && last.length >= 3) {
            const trunc = last.slice(0, -1);
            const table = {
                nom: last, erg: last + 'მ', dat: last + 'ს', gen: trunc + 'ის',
                ins: trunc + 'ით', adv: last + 'დ', in: last + 'ში', on: last + 'ზე',
                with: last + 'სთან', from: trunc + 'იდან', for: trunc + 'ისთვის',
                toward: trunc + 'ისკენ', to: last + 'მდე',
                pl_nom: trunc + 'ები', pl_erg: trunc + 'ებმა', pl_dat: trunc + 'ებს',
                pl_gen: trunc + 'ების', pl_ins: trunc + 'ებით', pl_in: trunc + 'ებში',
                pl_on: trunc + 'ებზე', pl_with: trunc + 'ებთან', pl_from: trunc + 'ებიდან',
                pl_for: trunc + 'ებისთვის', pl_to: trunc + 'ებამდე',
            };
            inflected = table[tag] || last;
        } else if (last && 'ეოუ'.includes(last[last.length - 1])) {
            const table = {
                nom: last, erg: last + 'მ', dat: last + 'ს', gen: last + 'ს',
                ins: last + 'თი', adv: last + 'დ', in: last + 'ში', on: last + 'ზე',
                with: last + 'სთან', from: last + 'დან', for: last + 'სთვის',
                toward: last + 'სკენ', to: last + 'მდე',
                pl_nom: last + 'ები', pl_erg: last + 'ებმა', pl_dat: last + 'ებს',
                pl_gen: last + 'ების', pl_ins: last + 'ებით', pl_in: last + 'ებში',
                pl_on: last + 'ებზე', pl_with: last + 'ებთან', pl_from: last + 'ებიდან',
                pl_for: last + 'ებისთვის', pl_to: last + 'ებამდე',
            };
            inflected = table[tag] || last;
        } else {
            const stem = last;
            const table = {
                nom: stem, erg: stem + 'მა', dat: stem + 'ს', gen: stem + 'ის',
                ins: stem + 'ით', adv: stem + 'ად', in: stem + 'ში', on: stem + 'ზე',
                with: stem + 'თან', from: stem + 'იდან', for: stem + 'ისთვის',
                toward: stem + 'ისკენ', to: stem + 'ამდე',
                pl_nom: stem + 'ები', pl_erg: stem + 'ებმა', pl_dat: stem + 'ებს', pl_gen: stem + 'ების',
            };
            inflected = table[tag] || last;
        }
        return prefix ? `${prefix} ${inflected}`.trim() : inflected;
    }

    const KA_PHONETIC_FOLD_MAP = {
        'ქ': 'კ', 'ყ': 'კ', 'ფ': 'პ', 'თ': 'ტ', 'ჭ': 'ჩ', 'წ': 'ც',
        'ძ': 'ზ', 'ჟ': 'ჯ', 'ღ': 'გ', 'ხ': 'ჰ', 'უ': 'ვ',
    };
    const KA_VOWELS_SET = new Set(['ა', 'ე', 'ი', 'ო', 'უ']);

    function foldKaPhonetic(str) {
        let out = '';
        for (const ch of String(str || '')) out += KA_PHONETIC_FOLD_MAP[ch] || ch;
        return out;
    }

    function kaPhoneticNorm(word) {
        const [stem] = stripKaCaseSuffix(word);
        return foldKaPhonetic(stem);
    }

    function enTokenToKaPhonetic(token) {
        let low = String(token || '').toLowerCase().replace(/[^a-z]/g, '');
        if (!low) return '';
        if (low.length >= 4 && low.endsWith('e') && !'aeiouy'.includes(low[low.length - 2])) {
            low = low.slice(0, -1);
        }
        const digraphs = [
            ['tch', 'ჩ'], ['sch', 'შ'], ['sh', 'შ'], ['ch', 'ჩ'], ['th', 'ტ'],
            ['ph', 'პ'], ['wh', 'ვ'], ['ck', 'კ'], ['qu', 'კვ'], ['ae', 'ე'],
            ['ai', 'ეი'], ['ay', 'ეი'], ['ei', 'ეი'], ['ee', 'ი'], ['oo', 'ვ'],
            ['ea', 'ი'], ['ou', 'ავ'], ['ow', 'ოვ'], ['gh', ''], ['kn', 'ნ'], ['wr', 'რ'],
        ];
        const single = {
            a: 'ა', b: 'ბ', c: 'კ', d: 'დ', e: 'ე', f: 'პ', g: 'გ',
            h: 'ჰ', i: 'ი', j: 'ჯ', k: 'კ', l: 'ლ', m: 'მ', n: 'ნ',
            o: 'ო', p: 'პ', q: 'კ', r: 'რ', s: 'ს', t: 'ტ', u: 'ვ',
            v: 'ვ', w: 'ვ', x: 'კს', y: 'ი', z: 'ზ',
        };
        let res = '';
        let i = 0;
        while (i < low.length) {
            let hit = false;
            for (const [dg, rep] of digraphs) {
                if (low.startsWith(dg, i)) {
                    res += rep;
                    i += dg.length;
                    hit = true;
                    break;
                }
            }
            if (hit) continue;
            const ch = low[i];
            if (i + 1 < low.length && low[i + 1] === ch && !'aeiou'.includes(ch)) i++;
            res += single[ch] || '';
            i++;
        }
        return foldKaPhonetic(res);
    }

    function levenshteinSim(a, b) {
        if (!a || !b) return 0;
        if (a === b) return 1;
        const la = a.length, lb = b.length;
        let prev = Array.from({ length: lb + 1 }, (_, j) => j);
        for (let i = 1; i <= la; i++) {
            const cur = [i];
            const ca = a[i - 1];
            for (let j = 1; j <= lb; j++) {
                const cost = ca === b[j - 1] ? 0 : 1;
                cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost);
            }
            prev = cur;
        }
        return Math.max(0, 1 - prev[lb] / Math.max(la, lb));
    }

    function phoneticSimilarityEnKa(enToken, kaWord) {
        if (!enToken || !kaWord || KA_COMMON_NON_ENTITY_WORDS.has(kaWord)) return 0;
        const a = enTokenToKaPhonetic(enToken);
        const [strippedStem] = stripKaCaseSuffix(kaWord);
        let b = foldKaPhonetic(strippedStem);
        // Preserve stem-final შ/ზ on nominative foreign surnames (e.g. Kirsch -> კირში)
        if (kaWord.endsWith('ი') && (kaWord.endsWith('ში') || kaWord.endsWith('ზე')) && kaWord.length >= 4) {
            const nomCand = foldKaPhonetic(kaWord.slice(0, -1));
            if (levenshteinSim(a, nomCand) > levenshteinSim(a, b)) b = nomCand;
        }
        if (a.length < 2 || b.length < 2) return 0;
        let fullSim = levenshteinSim(a, b);
        const ca = Array.from(a).filter(ch => !KA_VOWELS_SET.has(ch)).join('');
        const cb = Array.from(b).filter(ch => !KA_VOWELS_SET.has(ch)).join('');
        let consSim = (ca.length >= 2 && cb.length >= 2) ? levenshteinSim(ca, cb) : fullSim;
        if (enToken.toLowerCase().includes('th') && b.startsWith('ს') && a.startsWith('ტ')) {
            const altFull = levenshteinSim('ს' + a.slice(1), b);
            const altCons = (ca.length >= 2 && cb.length >= 2) ? levenshteinSim('ს' + ca.slice(1), cb) : altFull;
            fullSim = Math.max(fullSim, altFull * 0.96);
            consSim = Math.max(consSim, altCons * 0.96);
        }
        return 0.55 * fullSim + 0.45 * consSim;
    }

    function decomposeCompoundEnTerm(term) {
        const clean = String(term || '').trim().replace(/['’]s$/, '');
        if (!clean) return null;
        const parts = clean.split(/[\s-]+/).map(p => p.toLowerCase()).filter(Boolean);
        if (parts.length === 2) {
            const [p1, p2] = parts;
            const p2Sing = (p2.endsWith('s') && p2.length > 4 && !EN_COMPOUND_HEAD_KA_STEMS[p2]) ? p2.slice(0, -1) : p2;
            if (EN_COMPOUND_PREFIX_KA_STEMS[p1] && EN_COMPOUND_HEAD_KA_STEMS[p2Sing]) {
                return [EN_COMPOUND_PREFIX_KA_STEMS[p1], EN_COMPOUND_HEAD_KA_STEMS[p2Sing]];
            }
            return null;
        }
        if (parts.length === 1) {
            const w = parts[0];
            const wSing = (w.endsWith('s') && w.length > 6) ? w.slice(0, -1) : w;
            for (const [pref, prefStems] of Object.entries(EN_COMPOUND_PREFIX_KA_STEMS)) {
                if (wSing.startsWith(pref) && wSing.length > pref.length + 2) {
                    const rest = wSing.slice(pref.length);
                    if (EN_COMPOUND_HEAD_KA_STEMS[rest]) {
                        return [prefStems, EN_COMPOUND_HEAD_KA_STEMS[rest]];
                    }
                }
            }
        }
        return null;
    }

    function extractEnCompoundPrefixWord(term) {
        const clean = String(term || '').trim().replace(/['’]s$/, '').toLowerCase();
        const parts = clean.split(/[\s-]+/).filter(Boolean);
        if (parts.length === 2 && EN_COMPOUND_PREFIX_KA_STEMS[parts[0]]) return parts[0];
        if (parts.length === 1) {
            const w = parts[0];
            const wSing = (w.endsWith('s') && w.length > 6) ? w.slice(0, -1) : w;
            for (const pref of Object.keys(EN_COMPOUND_PREFIX_KA_STEMS)) {
                if (wSing.startsWith(pref) && wSing.length > pref.length + 2 && EN_COMPOUND_HEAD_KA_STEMS[wSing.slice(pref.length)]) {
                    return pref;
                }
            }
        }
        return '';
    }

    function extractKaSpansForCompound(georgianText, prefStems, headStems) {
        const matches = [];
        const tokens = [];
        for (const m of String(georgianText || '').matchAll(/[\u10A0-\u10FF]+/g)) {
            tokens.push([m.index, m.index + m[0].length, m[0]]);
        }
        const used = new Set();
        for (let i = 0; i < tokens.length - 1; i++) {
            const [s1, e1, w1] = tokens[i];
            const [s2, e2, w2] = tokens[i + 1];
            const gap = georgianText.slice(e1, s2);
            if (!/^\s+$/.test(gap)) continue;
            if (prefStems.some(ps => w1.startsWith(ps)) && headStems.some(hs => w2.startsWith(hs))) {
                matches.push([s1, e2, georgianText.slice(s1, e2), w2]);
                used.add(i);
                used.add(i + 1);
            }
        }
        for (let i = 0; i < tokens.length; i++) {
            if (used.has(i)) continue;
            const [s1, e1, w1] = tokens[i];
            if (w1.length < 7) continue;
            if (prefStems.some(ps => w1.startsWith(ps)) && headStems.some(hs => w1.slice(2).includes(hs))) {
                matches.push([s1, e1, w1, w1]);
            }
        }
        return matches;
    }

    function extractBilingualEntityLocks(source, translated, srcLang = 'en', tgtLang = 'ka') {
        if (!source || !translated) return {};
        const sLang = String(srcLang || 'en').toLowerCase().slice(0, 2);
        const tLang = String(tgtLang || 'ka').toLowerCase().slice(0, 2);
        const srcStr = String(source);
        const trStr = String(translated);
        const locks = {};

        if (sLang === 'en' && tLang === 'ka') {
            const kaTokens = [];
            for (const m of trStr.matchAll(/[\u10A0-\u10FF]+/g)) {
                kaTokens.push([m.index, m.index + m[0].length, m[0]]);
            }
            if (!kaTokens.length) return {};

            // A. Multi-word proper names (e.g. "Kaelen Thorne", "Robert Langdon", "Edmond Kirsch")
            const seenMulti = [];
            for (const m of srcStr.matchAll(/(?<![A-Za-z])([A-Z][a-z]{2,18}(?:\s+[A-Z][a-z]{2,18}){1,2})(?![A-Za-z])/g)) {
                const phrase = m[1].replace(/\s+/g, ' ').trim();
                const parts = phrase.split(' ');
                if (ENTITY_EXTRACT_STOPWORDS.has(parts[0].toLowerCase()) || ENTITY_EXTRACT_STOPWORDS.has(parts[parts.length - 1].toLowerCase())) continue;
                if (!seenMulti.includes(phrase)) seenMulti.push(phrase);
            }

            const lockedParts = new Set();
            for (const phrase of seenMulti.slice(0, 12)) {
                const comp = decomposeCompoundEnTerm(phrase);
                if (comp) {
                    const cHits = extractKaSpansForCompound(trStr, comp[0], comp[1]);
                    if (cHits.length) {
                        const [, , rawSpan, lastW] = cHits[0];
                        const spanParts = rawSpan.split(/\s+/);
                        const normLast = normalizeKaWordToNominative(lastW);
                        locks[phrase] = spanParts.length > 1 ? `${spanParts.slice(0, -1).join(' ')} ${normLast}`.trim() : normLast;
                        continue;
                    }
                }
                const enParts = phrase.split(' ');
                const k = enParts.length;
                let bestScore = 0;
                let bestSpan = null;
                for (let i = 0; i <= kaTokens.length - k; i++) {
                    let okGap = true;
                    for (let j = 0; j < k - 1; j++) {
                        if (!/^\s+$/.test(trStr.slice(kaTokens[i + j][1], kaTokens[i + j + 1][0]))) {
                            okGap = false;
                            break;
                        }
                    }
                    if (!okGap) continue;
                    const candWords = [];
                    for (let j = 0; j < k; j++) candWords.push(kaTokens[i + j][2]);
                    const sims = enParts.map((ep, j) => phoneticSimilarityEnKa(ep, candWords[j]));
                    if (sims.every(sc => sc >= 0.56)) {
                        const avgSc = sims.reduce((a, b) => a + b, 0) / k;
                        if (avgSc >= 0.66 && avgSc > bestScore) {
                            bestScore = avgSc;
                            bestSpan = candWords;
                        }
                    }
                }
                if (bestSpan) {
                    const normLast = normalizeKaWordToNominative(bestSpan[bestSpan.length - 1], enParts[enParts.length - 1]);
                    locks[phrase] = [...bestSpan.slice(0, -1), normLast].join(' ');
                    for (let j = 0; j < enParts.length; j++) {
                        const ep = enParts[j];
                        if (ep.length >= 4 && !ENTITY_EXTRACT_STOPWORDS.has(ep.toLowerCase()) && !locks[ep]) {
                            locks[ep] = normalizeKaWordToNominative(bestSpan[j], ep);
                            lockedParts.add(ep);
                        }
                    }
                }
            }

            // B. Compound & unique capitalized single-word book terms (e.g. "Glassweaver")
            const singleCandidates = [];
            for (const m of srcStr.matchAll(/(?<![A-Za-z])([A-Z][a-z]{5,24})(?![A-Za-z])/g)) {
                const tok = m[1];
                const tokBase = (tok.endsWith('s') && decomposeCompoundEnTerm(tok.slice(0, -1))) ? tok.slice(0, -1) : tok;
                if (ENTITY_EXTRACT_STOPWORDS.has(tokBase.toLowerCase()) || locks[tokBase]) continue;
                if (decomposeCompoundEnTerm(tokBase) && !singleCandidates.includes(tokBase)) singleCandidates.push(tokBase);
            }
            for (const m of srcStr.matchAll(/(?<=[a-z,;:]\s)([A-Z][a-z]{3,20})(?![A-Za-z])/g)) {
                const tok = m[1];
                if (ENTITY_EXTRACT_STOPWORDS.has(tok.toLowerCase()) || locks[tok] || lockedParts.has(tok)) continue;
                if (!singleCandidates.includes(tok)) singleCandidates.push(tok);
            }

            for (const tok of singleCandidates.slice(0, 16)) {
                const comp = decomposeCompoundEnTerm(tok);
                if (comp) {
                    const cHits = extractKaSpansForCompound(trStr, comp[0], comp[1]);
                    if (cHits.length) {
                        const [, , rawSpan, lastW] = cHits[0];
                        const spanParts = rawSpan.split(/\s+/);
                        const normLast = normalizeKaWordToNominative(lastW);
                        locks[tok] = spanParts.length > 1 ? `${spanParts.slice(0, -1).join(' ')} ${normLast}`.trim() : normLast;
                        continue;
                    }
                }
                let bestSc = 0;
                let bestW = '';
                for (const [, , kw] of kaTokens) {
                    if (kw.length < 4) continue;
                    const sc = phoneticSimilarityEnKa(tok, kw);
                    if (sc >= 0.72 && sc > bestSc) {
                        bestSc = sc;
                        bestW = kw;
                    }
                }
                if (bestW) locks[tok] = normalizeKaWordToNominative(bestW, tok);
            }
        } else if (sLang === 'ka' && tLang === 'en') {
            const kaWords = (srcStr.match(/[\u10A0-\u10FF]{4,}/g) || []).filter(w => !KA_COMMON_NON_ENTITY_WORDS.has(w));
            const enNames = [];
            for (const m of trStr.matchAll(/(?<=[a-z,;:]\s)([A-Z][a-z]{3,20})(?![A-Za-z])/g)) {
                const enTok = m[1];
                if (!ENTITY_EXTRACT_STOPWORDS.has(enTok.toLowerCase()) && !enNames.includes(enTok)) enNames.push(enTok);
            }
            for (const enTok of enNames.slice(0, 10)) {
                let bestSc = 0;
                let bestKa = '';
                for (const kw of kaWords) {
                    const sc = phoneticSimilarityEnKa(enTok, kw);
                    if (sc >= 0.74 && sc > bestSc) {
                        bestSc = sc;
                        bestKa = kw;
                    }
                }
                if (bestKa) locks[normalizeKaWordToNominative(bestKa)] = enTok;
            }
        }

        return locks;
    }

    const KA_LITERAL_NOUN_SOURCE_GUARDS = {
        'მტვერ': /\b(?:dust|powder|ash|ashes|soot)\b/i,
        'ფანჯარ': /\bwindows?\b/i,
        'ფანჯრ': /\bwindows?\b/i,
        'ბოთლ': /\bbottles?\b/i,
        'ჭიქ': /\b(?:cups?|mugs?|goblets?|tumblers?)\b/i,
        'კარ': /\b(?:doors?|gates?)\b/i,
        'კედელ': /\bwalls?\b/i,
        'კედლ': /\bwalls?\b/i,
        'იატაკ': /\bfloors?\b/i,
        'სახურავ': /\broofs?\b/i,
        'ნამსხვრევ': /\b(?:shards?|splinters?|fragments?|pieces?)\b/i,
        'პრიზმ': /\bprisms?\b/i,
        'ლინზ': /\blens(?:es)?\b/i,
        'სარკ': /\bmirrors?\b/i,
        'თას': /\b(?:chalices?|bowls?|cups?)\b/i,
        'თაღ': /\barch(?:es)?\b/i,
        'ხიდ': /\bbridges?\b/i,
        'კოშკ': /\btowers?\b/i,
        'დარბაზ': /\bhalls?\b/i,
        'სასახლ': /\bpalaces?\b/i,
        'თვალ': /\beyes?\b/i,
        'ქალაქ': /\bcit(?:y|ies)\b/i,
        'სახლ': /\bhouses?\b/i,
    };

    const KA_POSTPOSITION_OR_VERB_STOP = new Set([
        'ქვეშ', 'ზემოთ', 'ქვემოთ', 'შემდეგ', 'გარეშე', 'მიუხედავად', 'შორის', 'გარშემო',
        'მიღმა', 'წინ', 'უკან', 'გასწვრივ', 'მსგავსად', 'ნაცვლად', 'გამო', 'მიერ', 'მიმართ',
        'იყო', 'არის', 'იქნება', 'გახდა', 'ჩანდა', 'ეკიდა', 'იდგა', 'დევს', 'აქვს', 'ჰქონდა',
    ]);

    function unifyGeorgianEntityTerm(sourceText, georgianText, enTerm, canonicalKa) {
        const src = String(sourceText || '');
        const ka = String(georgianText || '');
        const enClean = String(enTerm || '').trim();
        const kaClean = String(canonicalKa || '').trim();
        if (!src || !ka || enClean.length < 3 || kaClean.length < 3) return { text: ka, changed: false };

        if (!new RegExp(`\\b${escapeRegex(enClean)}(?:s|'s|’s)?\\b`, 'i').test(src)) {
            return { text: ka, changed: false };
        }

        const kaCanonWords = kaClean.match(/[\u10A0-\u10FF]+/g) || [];
        if (!kaCanonWords.length) return { text: ka, changed: false };
        const canonStems = kaCanonWords.map(extractKaStem);

        let out = ka;
        let changed = false;

        // Pass 1: Untransliterated raw Latin leak (optionally with hyphenated Georgian case suffix)
        const latinRe = new RegExp(
            `(?<![A-Za-z])${escapeRegex(enClean)}(s)?(?:-(ებისთვის|ებიდან|ებთან|ებში|ებზე|ებმა|ების|ებით|ებს|ები|ისთვის|ისკენ|იდან|ამდე|თან|ში|ზე|მა|ის|ით|ად|ს))?(?![A-Za-zა-ჰ])`,
            'gi'
        );
        const afterLatin = out.replace(latinRe, (_, isPl, hsuf) => {
            let ctag = isPl ? 'pl_nom' : 'nom';
            if (hsuf) [, ctag] = stripKaCaseSuffix('ქქქ' + hsuf);
            return inflectGeorgianLemma(kaClean, ctag);
        });
        if (afterLatin !== out) { out = afterLatin; changed = true; }

        // Pass 2: Compound literary term drift (e.g. Glassweaver: მინის მქსოველს -> შუშის მქსოველს)
        const comp = decomposeCompoundEnTerm(enClean);
        if (comp) {
            const cHits = extractKaSpansForCompound(out, comp[0], comp[1]);
            for (let idx = cHits.length - 1; idx >= 0; idx--) {
                const [start, end, rawSpan, lastW] = cHits[idx];
                const spanWords = rawSpan.split(/\s+/);
                if (spanWords.length === kaCanonWords.length && spanWords.every((sw, j) => sw.startsWith(canonStems[j]))) {
                    continue;
                }
                const [, ctag] = stripKaCaseSuffix(lastW);
                const repl = inflectGeorgianLemma(kaClean, ctag);
                if (repl && repl !== rawSpan) {
                    out = out.slice(0, start) + repl + out.slice(end);
                    changed = true;
                }
            }

            // Pass 2b: Modifier-anchored compound hallucination recovery (e.g. შუშის მტვერი -> შუშის ქსოვა)
            if (!canonStems.every(cs => stemInText(cs, out))) {
                const enPrefWord = extractEnCompoundPrefixWord(enClean);
                const standalonePrefInSrc = Boolean(enPrefWord && new RegExp(`\\b${escapeRegex(enPrefWord)}s?\\b`, 'i').test(src));
                if (!standalonePrefInSrc) {
                    const tokens = [];
                    for (const m of out.matchAll(/[\u10A0-\u10FF]+/g)) tokens.push([m.index, m.index + m[0].length, m[0]]);
                    const modRepls = [];
                    for (let idxT = 0; idxT < tokens.length - 1; idxT++) {
                        const [s1, e1, w1] = tokens[idxT];
                        const [s2, e2, w2] = tokens[idxT + 1];
                        if (!/^\s+$/.test(out.slice(e1, s2))) continue;
                        if (!comp[0].some(ps => w1.startsWith(ps))) continue;
                        if (w2.length < 4 || KA_COMMON_NON_ENTITY_WORDS.has(w2) || KA_POSTPOSITION_OR_VERB_STOP.has(w2)) continue;
                        if (/(?:ობდა|ავდა|ებდა|ოდა|ავს|ებს|დეს|ნენ|ოდნენ)$/.test(w2)) continue;
                        let guarded = false;
                        for (const [gStem, gRe] of Object.entries(KA_LITERAL_NOUN_SOURCE_GUARDS)) {
                            if (w2.startsWith(gStem) && gRe.test(src)) { guarded = true; break; }
                        }
                        if (guarded) continue;
                        const [, ctag] = stripKaCaseSuffix(w2);
                        const repl = inflectGeorgianLemma(kaClean, ctag);
                        if (repl && repl !== out.slice(s1, e2)) modRepls.push([s1, e2, repl]);
                    }
                    for (let r = modRepls.length - 1; r >= 0; r--) {
                        const [s, e, repl] = modRepls[r];
                        out = out.slice(0, s) + repl + out.slice(e);
                        changed = true;
                    }
                }
            }

            // Pass 2c: Phonetic transliteration drift of compound term (e.g. გლასვივერს -> შუშის მქსოველს)
            if (!canonStems.some(cs => stemInText(cs, out))) {
                const tokMatches = Array.from(out.matchAll(/[\u10A0-\u10FF]{5,}/g));
                for (let idx = tokMatches.length - 1; idx >= 0; idx--) {
                    const mTok = tokMatches[idx];
                    const w = mTok[0];
                    if (phoneticSimilarityEnKa(enClean, w) >= 0.72) {
                        const [, ctag] = stripKaCaseSuffix(w);
                        const repl = inflectGeorgianLemma(kaClean, ctag);
                        if (repl && repl !== w) {
                            out = out.slice(0, mTok.index) + repl + out.slice(mTok.index + w.length);
                            changed = true;
                        }
                    }
                }
            }
            return { text: out, changed };
        }

        // Pass 3: Multi-word proper name phonetic drift (e.g. Kaelen Thorne: კაელენ სორნმა -> კელენ თორნმა)
        const enParts = enClean.split(/\s+/);
        if (enParts.length >= 2 && enParts.every(p => /^[A-Z]/.test(p))) {
            const k = enParts.length;
            const kaToks = [];
            for (const m of out.matchAll(/[\u10A0-\u10FF]+/g)) kaToks.push([m.index, m.index + m[0].length, m[0]]);
            const repls = [];
            let i = 0;
            while (i <= kaToks.length - k) {
                let okGap = true;
                for (let j = 0; j < k - 1; j++) {
                    if (!/^\s+$/.test(out.slice(kaToks[i + j][1], kaToks[i + j + 1][0]))) { okGap = false; break; }
                }
                if (!okGap) { i++; continue; }
                const candWords = [];
                for (let j = 0; j < k; j++) candWords.push(kaToks[i + j][2]);
                if (candWords.length === kaCanonWords.length && candWords.every((cw, j) => cw.startsWith(canonStems[j]))) {
                    i += k;
                    continue;
                }
                const sims = enParts.map((ep, j) => phoneticSimilarityEnKa(ep, candWords[j]));
                if (sims.every(sc => sc >= 0.54) && (sims.reduce((a, b) => a + b, 0) / k) >= 0.65) {
                    let [, ctag] = stripKaCaseSuffix(candWords[k - 1]);
                    if ((ctag === 'in' || ctag === 'on') && (kaClean.endsWith('ში') || kaClean.endsWith('ზე'))) {
                        ctag = 'nom';
                    }
                    const repl = inflectGeorgianLemma(kaClean, ctag);
                    const spanStart = kaToks[i][0], spanEnd = kaToks[i + k - 1][1];
                    if (repl && repl !== out.slice(spanStart, spanEnd)) repls.push([spanStart, spanEnd, repl]);
                    i += k;
                    continue;
                }
                i++;
            }
            for (let r = repls.length - 1; r >= 0; r--) {
                const [s, e, repl] = repls[r];
                out = out.slice(0, s) + repl + out.slice(e);
                changed = true;
            }
            return { text: out, changed };
        }

        // Pass 4: Single-word proper name phonetic drift (e.g. Kaelen: კაელენმა -> კელენმა)
        if (
            enParts.length === 1
            && enClean.length >= 4
            && /^[A-Z]/.test(enClean)
            && !ENTITY_EXTRACT_STOPWORDS.has(enClean.toLowerCase())
            && kaCanonWords.length === 1
        ) {
            const canonStem = canonStems[0];
            const tokMatches = Array.from(out.matchAll(/[\u10A0-\u10FF]{4,}/g));
            for (let idx = tokMatches.length - 1; idx >= 0; idx--) {
                const mTok = tokMatches[idx];
                const w = mTok[0];
                if (w.startsWith(canonStem) || KA_COMMON_NON_ENTITY_WORDS.has(w)) continue;
                if (phoneticSimilarityEnKa(enClean, w) >= 0.72) {
                    const [, ctag] = stripKaCaseSuffix(w);
                    const repl = inflectGeorgianLemma(kaClean, ctag);
                    if (repl && repl !== w) {
                        out = out.slice(0, mTok.index) + repl + out.slice(mTok.index + w.length);
                        changed = true;
                    }
                }
            }
        }

        return { text: out, changed };
    }

    // ── Source-Triggered Per-Chunk Micro-Hints ([Chunk Locks], <0.3ms) ──
    const KA_PARONYM_CHUNK_RULES = [
        [/(?<![\u10A0-\u10FF])კედ(?:არ|რ(?:ის|ი|მა|ს|ით|ებ[ა-ჰ]*|ში|ზე|თან|იდან)?)(?![ა-ჰ])/, null, 'კედარი/კედრის = cedar tree (NOT wall/fortress)'],
        [/(?<![\u10A0-\u10FF])მეფ(?:ე|ეს|ემ|ის|ეთ|ებ[ა-ჰ]*)(?![ა-ჰ])/, /(?<![\u10A0-\u10FF])(?:თამარ|დავით|ერეკლ|გიორგ)/, 'მეფე/მეფეს = the king (keep generic; do NOT invent a specific monarch name unless named in source)'],
        [/(?<![\u10A0-\u10FF])ტყვ(?:ე|ედ|ეს|ემ|ის|ეობ[ა-ჰ]*|ებ[ა-ჰ]*)(?![ა-ჰ])/, null, 'ტყვე = captive/prisoner (NOT forest/ტყე)'],
        [/(?<![\u10A0-\u10FF])მთავარ(?:ი|მა|ს|ის|ით|ებ[ა-ჰ]*)?(?![ა-ჰ])/, null, 'მთავარი = main/chief/prince (NOT moon/მთვარე)'],
        [/(?<![\u10A0-\u10FF])ბრალ(?:ი|მა|ს|ის|ით|დებ[ა-ჰ]*)(?![ა-ჰ])/, null, 'ბრალი = guilt/blame (NOT blind/ბრმა)'],
        [/(?<![\u10A0-\u10FF])მსახურ(?:ი|მა|ს|ის|ად|ებ[ა-ჰ]*)(?![ა-ჰ])/, null, 'მსახური = servant/attendant (NOT job/employment)'],
        [/(?<![\u10A0-\u10FF])წყ(?:ალ(?:ი|მა|ს|ში|ზე|თან)?|ლ(?:ის|ით|იდან|ებ[ა-ჰ]*))(?![ა-ჰ])/, null, 'წყალი/წყლის = water (NOT year/წელი)'],
        [/(?<![\u10A0-\u10FF])ხევ(?:ი|მა|ს|ის|ში|ით)(?![ა-ჰ])/, /(?<![\u10A0-\u10FF])ხელ(?:ი|მა|ს|ის|ში|ით|ებ)/, 'ხევი = gorge/ravine (NOT hand/ხელი)'],
        [/(?<![\u10A0-\u10FF])ციხ(?:ე|ემ|ეს|ის|ეში|ეებ)(?![ა-ჰ])/, /წიგნ/, 'ციხე = fortress/prison (NOT book/წიგნი)'],
        [/(?<![\u10A0-\u10FF])ბაღ(?:ი|მა|ს|ის|ში|ებ)(?![ა-ჰ])/, /(?<![\u10A0-\u10FF])ბარ(?:ი|ში|ის|ს|იდან)(?![ა-ჰ])/, 'ბაღი = garden/orchard (NOT bar/tavern/lowland)'],
        [/(?<![\u10A0-\u10FF])ბარ(?:ი|ში|ის|ს|იდან)(?![ა-ჰ])/, /(?<![\u10A0-\u10FF])ბაღ(?:ი|მა|ს|ის|ში|ებ)(?![ა-ჰ])/, 'ბარი = lowland/plain/bar (NOT garden/orchard)'],
        [/(?<![\u10A0-\u10FF])გუნდ(?:ი|მა|ს|ის|ში|ებ)(?![ა-ჰ])/, /(?<![\u10A0-\u10FF])გულ(?:ი|მა|ს|ის|ით|ში)(?![ა-ჰ])/, 'გუნდი = team/choir/squad (NOT heart/გული)'],
    ];

    const KA_CONTEXTUAL_PARONYM_CHUNK_RULES = [
        [/(?<![\u10A0-\u10FF])ხელ(?:ი|მა|ს|ის|ით|ში|ებ)(?![ა-ჰ])/, /ხევ|მთ|მდინარ|კლდ/, /(?<![\u10A0-\u10FF])ხევ(?:ი|მა|ს|ის|ში|ით|ებ)/, 'ხელი = hand/arm (NOT gorge/ravine)'],
        [/(?<![\u10A0-\u10FF])წიგნ(?:ი|მა|ს|ის|ში|ებ)(?![ა-ჰ])/, /ციხ|კოშკ|გალავან|მეფ|ომ|ჯარ/, /(?<![\u10A0-\u10FF])ციხ(?:ე|ემ|ეს|ის|ეში|ეებ)/, 'წიგნი = book (NOT fortress/prison)'],
        [/(?<![\u10A0-\u10FF])გულ(?:ი|მა|ს|ის|ით|ში)(?![ა-ჰ])/, /გუნდ|სიმღერ|მგალობელ|მოთამაშ/, /(?<![\u10A0-\u10FF])გუნდ(?:ი|მა|ს|ის|ში|ებ)/, 'გული = heart (NOT choir/team)'],
    ];

    const KA_IDIOM_AND_CULTURE_CHUNK_RULES = [
        [/(?<![\u10A0-\u10FF])სულ(?:ი|ს)\s+(?:მოითქვ|ითქვამ)/, 'სული მოითქვა = caught his/her breath (NOT calm down)'],
        [/(?<![\u10A0-\u10FF])ენით\s+დაკოდილ/, 'ენით დაკოდილი = wounded by harsh words'],
        [/(?<![\u10A0-\u10FF])ხელ(?:ი|ს)\s+ჩაიქნი/, 'ხელი ჩაიქნია = gave up'],
        [/(?<![\u10A0-\u10FF])ფეხ(?:ი|ს)\s+(?:აუწყ|უწყობ)/, 'ფეხი აუწყო = kept pace with'],
        [/(?<![\u10A0-\u10FF])გულთან\s+ახლოს\s+მიიტან/, 'გულთან ახლოს მიიტანა = took deeply to heart'],
        [/(?<![\u10A0-\u10FF])დილაუთენია(?![ა-ჰ])/, "დილაუთენია = at dawn (adverb, NOT a person's name)"],
        [/(?<![\u10A0-\u10FF])ნეტავ(?![ა-ჰ])/, 'ნეტავ = if only / I wish (preserve exact verb person/number)'],
        [/(?<![\u10A0-\u10FF])თურმე(?![ა-ჰ])/, 'თურმე = apparently / evidently / it turned out'],
        [/(?<![\u10A0-\u10FF])ბებია/, 'ბებია = grandmother (NOT aunt)'],
        [/(?<![\u10A0-\u10FF])სვეტიცხოვ/, 'სვეტიცხოველი = Svetitskhoveli'],
        [/(?<![\u10A0-\u10FF])მცხეთ/, 'მცხეთა = Mtskheta'],
        [/(?<![\u10A0-\u10FF])სვანეთ/, 'სვანეთი = Svaneti'],
        [/(?<![\u10A0-\u10FF])ვაჟა-ფშაველ/, 'ვაჟა-ფშაველა = Vazha-Pshavela'],
        [/(?<![\u10A0-\u10FF])რუსთაველ/, 'შოთა რუსთაველი = Shota Rustaveli'],
        [/(?<![\u10A0-\u10FF])ვეფხისტყაოს/, "ვეფხისტყაოსანი = The Knight in the Panther's Skin"],
        [/(?<![\u10A0-\u10FF])დავით\s+აღმაშენებ/, 'დავით აღმაშენებელი = David the Builder'],
        [/(?<![\u10A0-\u10FF])თამარ\s+მეფ|მეფე\s+თამარ/, 'თამარ მეფე = Queen Tamar'],
        [/(?<![\u10A0-\u10FF])გელათ/, 'გელათი = Gelati'],
        [/(?<![\u10A0-\u10FF])ვარძი/, 'ვარძია = Vardzia'],
        [/(?<![\u10A0-\u10FF])გული\s+დასწყდ/, 'გული დასწყდა = felt disappointed/heartbroken'],
        [/(?<![\u10A0-\u10FF])თვალი\s+გაუსწორ/, 'თვალი გაუსწორა = faced squarely / looked straight in the eye'],
        [/(?<![\u10A0-\u10FF])ფეხი\s+აითრი/, "ფეხი აითრია = dragged one's feet / hesitated"],
        [/(?<![\u10A0-\u10FF])კბილი\s+დაადგ/, "კბილი დაადგა = set one's sights on"],
        [/(?<![\u10A0-\u10FF])თავი\s+შეიკავ/, 'თავი შეიკავა = held back / refrained'],
        [/(?<![\u10A0-\u10FF])ყურადღება\s+არ\s+მიაქცი/, 'ყურადღება არ მიაქცია = paid no attention'],
        [/(?<![\u10A0-\u10FF])ენა\s+ჩაუვარდ/, 'ენა ჩაუვარდა = was left speechless'],
        [/(?<![\u10A0-\u10FF])გულზე\s+მოეშვ/, 'გულზე მოეშვა = felt a wave of relief'],
        [/(?<![\u10A0-\u10FF])ხელცარიელ/, 'ხელცარიელი = empty-handed'],
        [/(?<![\u10A0-\u10FF])უკან\s+არ\s+დაიხი/, 'უკან არ დაიხია = did not back down'],
        [/(?<![\u10A0-\u10FF])თავი\s+მოაბ/, 'თავი მოაბა = managed to finish / pulled together'],
        [/(?<![\u10A0-\u10FF])შუბლი\s+შეიკრ/, "შუბლი შეიკრა = furrowed one's brow / frowned"],
        [/(?<![\u10A0-\u10FF])მხრები\s+აიჩეჩ/, 'მხრები აიჩეჩა = shrugged'],
        [/(?<![\u10A0-\u10FF])ცაზე\s+ფრინავ/, 'ცაზე ფრინავდა = was over the moon'],
        [/(?<![\u10A0-\u10FF])ქვა\s+ქვაზე\s+არ\s+დატოვ/, 'ქვა ქვაზე არ დატოვა = left no stone unturned'],
        [/(?<![\u10A0-\u10FF])თვალი\s+მოჰკრ/, 'თვალი მოჰკრა = caught sight of'],
        [/(?<![\u10A0-\u10FF])ყური\s+მოჰკრ/, 'ყური მოჰკრა = overheard'],
        [/(?<![\u10A0-\u10FF])გული\s+შეეკუმშ/, "გული შეეკუმშა = one's heart sank"],
        [/(?<![\u10A0-\u10FF])ხმა\s+ჩაუწყდ/, "ხმა ჩაუწყდა = one's voice broke"],
    ];

    // Generated by scripts/tune-ka-senses.py
    const KA_SENSE_WEIGHTS = {"bank":[["ბანკი","ნაპირი"],{"above":-33,"account":100,"approved":105,"banker":100,"barge":-100,"boat":-152,"bridge":-100,"canal":-100,"capital":100,"coin":100,"coins":100,"credit":170,"currency":100,"current":-100,"debt":100,"deposit":100,"deposits":78,"downstream":-100,"embankment":-100,"ferry":-100,"financing":68,"flood":-100,"gold":100,"grassy":-78,"harbor":-100,"harbour":-100,"interest":142,"ledger":100,"lined":-52,"loan":137,"loans":100,"merchant":100,"mint":100,"mist":-100,"money":100,"mortgage":152,"mud":-100,"muddy":-52,"pier":-100,"quay":-100,"raised":42,"rates":42,"reached":-52,"reed":-100,"reeds":-152,"refused":52,"river":-191,"sat":-78,"savings":78,"shore":-100,"silt":-100,"steep":-33,"stream":-152,"teller":100,"tide":-100,"treasury":100,"upstream":-100,"vault":100,"vessel":-100,"water":-100,"waterfront":-100,"wharf":-100,"willow":-100}],
    "sentence":[["წინადადება","განაჩენი"],{"aloud":78,"appealed":-112,"bailiff":-100,"bars":-100,"book":100,"cell":-100,"charge":-100,"clause":100,"comma":100,"condemned":-100,"contains":78,"court":-152,"courtroom":-100,"crime":-100,"ended":78,"execution":-100,"exile":-100,"grammar":100,"guilty":-100,"harsh":-71,"imposed":-99,"imprisonment":-100,"ink":100,"judge":-174,"magistrate":-100,"manuscript":100,"murder":-112,"notebook":100,"overturned":-52,"page":100,"paragraph":170,"phrase":100,"prison":-100,"punctuation":78,"read":78,"reduced":-46,"rewrite":143,"short":55,"trial":-100,"verb":78,"verdict":-100,"warden":-100,"word":100,"words":100}],
    "cell":[["საკანი","უჯრედი"],{"bacteria":-100,"bacterial":-100,"bar":100,"bars":100,"bench":100,"biological":-100,"biology":-100,"biopsy":-100,"blood":-131,"cancer":-170,"chain":100,"charge":100,"clinic":-100,"clinical":-100,"corridor":100,"court":100,"culture":-100,"cultures":-100,"damp":100,"divide":-100,"divided":-112,"division":-112,"dna":-100,"doctor":-100,"door":55,"dungeon":100,"genome":-100,"guard":152,"guards":100,"hospital":-100,"immune":-100,"inmate":112,"iron":100,"jailer":100,"key":100,"lab":-100,"laboratory":-100,"lock":100,"locked":143,"magistrate":100,"medical":-100,"medicine":-100,"membrane":-170,"microscope":-131,"nucleus":-170,"organ":-100,"organism":-100,"pathogen":-100,"pathology":-100,"patient":-100,"patients":-100,"physician":-100,"prison":170,"prisoner":100,"protein":-100,"rna":-100,"sentence":100,"solitary":112,"specimen":-100,"stone":100,"strain":-100,"strains":-100,"surgeon":-100,"tissue":-100,"tumor":-100,"unlocked":52,"vaccine":-100,"vessel":-100,"vessels":-100,"viral":-100,"virus":-100,"warden":100}],
    "letter":[["ასო","წერილი"],{"alphabet":196,"arrived":-78,"begins":40,"capital":112,"carved":100,"chiseled":100,"courier":-100,"deliver":-100,"engraved":100,"envelope":-170,"fold":-100,"folded":-100,"font":100,"initial":100,"ink":-100,"inscription":100,"lowercase":112,"mail":-78,"mailed":-112,"paper":-100,"plaque":100,"post":-100,"posted":-112,"represents":78,"seal":-100,"sealed":-112,"send":-100,"sent":-100,"signed":-170,"spelled":100,"uppercase":112,"vowel":78,"wax":-100,"written":-100,"wrote":-100}],
    "draft":[["ორპირი","მონახაზი"],{"air":40,"blew":100,"book":-112,"candle":100,"cellar":100,"chapter":-100,"chill":100,"chilly":112,"chimney":100,"cold":196,"corrected":-78,"corridor":100,"door":170,"early":-52,"editor":-78,"essay":-100,"flicker":100,"ink":-100,"letter":-100,"manuscript":-152,"novel":-112,"paper":-100,"revise":-100,"revised":-157,"revision":-100,"shiver":100,"speech":-100,"stone":100,"text":-100,"treaty":-100,"wind":100,"window":204,"wrote":-100}],
    "interest":[["პროცენტი","ინტერესი"],{"accrued":62,"annual":78,"aroused":-78,"art":-78,"bank":78,"charges":78,"compound":112,"history":-78,"keen":-78,"loan":123,"lost":-78,"pay":62,"politics":-78,"public":-78,"rate":78,"reading":-78,"savings":112,"science":-112,"showed":-78,"took":-78}],
    "press":[["პრესა","საბეჭდი დაზგა"],{"conference":112,"coverage":78,"election":78,"free":112,"freedom":112,"ink":-124,"journalists":112,"movable":-36,"news":78,"operated":-46,"pages":-78,"printed":-78,"printing":-173,"reported":78,"type":-36}],
    "voice":[["ხმა","გვარი"],{"active":-143,"construction":-48,"echoed":112,"familiar":78,"gentle":55,"grammar":-112,"heard":143,"passive":-167,"sounded":78,"trembling":112,"use":-55,"verb":-48,"weak":78,"whispered":78}]};
    const senseForms = new Map();
    for (const lemma of Object.keys(KA_SENSE_WEIGHTS)) {
        senseForms.set(lemma, lemma);
        senseForms.set(lemma === 'press' ? 'presses' : lemma + 's', lemma);
    }

    // Scope hints to a single occurrence and nearby evidence. Never force
    // one chapter-wide translation onto mixed senses in the same chunk.
    function localSenses(source) {
        const result = new Map();
        for (const sentence of source.toLowerCase().split(/[.!?;\n]+/)) {
            const tokens = sentence.match(/[a-z]+/g) || [];
            for (let i = 0; i < tokens.length; i++) {
                const lemma = senseForms.get(tokens[i]);
                if (!lemma) continue;
                if (result.has(lemma) ||
                    (lemma === 'cell' && /^(?:phones?|battery|tower)$/.test(tokens[i + 1])) ||
                    (lemma === 'press' && /^(?:the|a|this|it)$/.test(tokens[i + 1]))) {
                    result.set(lemma, '');
                    continue;
                }
                const [labels, weights] = KA_SENSE_WEIGHTS[lemma];
                let pos = 0, neg = 0;
                for (const t of new Set(tokens.slice(Math.max(0, i - 6), i + 7))) {
                    const weight = Object.hasOwn(weights, t) ? weights[t] : 0;
                    if (weight > 0) pos += weight;
                    else neg -= weight;
                }
                const safe = Math.min(pos, neg) < 75 && Math.abs(pos - neg) >= 95;
                result.set(lemma, safe ? labels[Number(neg > pos)] : '');
            }
        }
        return result;
    }

    // Phrase-specific readings take precedence over chapter defaults, never over book terms.
    const KA_PHRASE_HINTS = [
        [/\b(?:could(?:\s+not|n['’]t)\s+(?:see|hear|move|speak|remember|find|read)\s+(?:it\s+|them\s+|him\s+|her\s+)?(?:anymore|any\s+longer)|could\s+no\s+longer\s+(?:see|hear|move|speak|remember|find|read))\b/i, "could no longer = ვეღარ (lost ability)", "no longer"],
        [/\b(?:still\s+(?:could\s+not|couldn['’]t)\s+(?:see|hear|move|speak|remember|find|read))\b/i, "still could not = ჯერ კიდევ ვერ", "could not (inability)"],
        [/\b(?:(?:had\s+not|hadn['’]t|has\s+not|hasn['’]t|have\s+not|haven['’]t)\s+yet)\b/i, "not yet = ჯერ არ", ""],
        [/\b(?:(?:did\s+not|didn['’]t)\s+have\s+to)\b/i, "did not have to = არ იყო საჭირო (no obligation)", ""],
        [/\b(?:(?:you|we|they|he|she)\s+(?:must\s+not|mustn['’]t))\b/i, "must not = არ უნდა + optative (prohibition)", ""],
        [/\b(?:(?:i|he|she|we|they|you)\s+(?:used\s+to|would\s+often)\s+(?:go|walk|visit|read|play|sit|tell|watch|meet|spend|write|see))\b/i, "past habit = imperfect + ხოლმე where natural", ""],
        [/\b(?:(?:he|she)(?:\s+had|['’]d)\s+never\s+seen)\b/i, "had never seen = არასოდეს ენახა", ""],
        [/\b(?:(?:he|she)\s+(?:did\s+not|didn['’]t)\s+say\s+a\s+word)\b/i, "did not say a word = სიტყვაც არ უთქვამს", ""],
        [/\b(?:(?:he|she)\s+(?:could\s+not|couldn['’]t)\s+help\s+(?:smiling|laughing))\b/i, "could not help = თავი ვერ შეიკავა (involuntary reaction)", ""],
        [/\b(?:(?:he|she)\s+shook\s+(?:his|her)\s+head)(?!\s+of\b)\b/i, "shook head = თავი გააქნია", ""],
        [/\b(?:(?:he|she)\s+nodded\s+(?:his|her)\s+head)\b/i, "nodded = თავი დაუქნია", ""],
        [/\b(?:(?:he|she)\s+(?:glanced|looked)\s+over\s+(?:his|her)\s+shoulder)\b/i, "looked over shoulder = უკან მოიხედა", ""],
        [/\b(?:(?:he|she)\s+took\s+a\s+deep\s+breath)\b/i, "took a deep breath = ღრმად ჩაისუნთქა", ""],
        [/\b(?:(?:he|she)\s+raised\s+(?:his|her)\s+eyebrows)\b/i, "raised eyebrows = წარბები აზიდა", ""],
        [/\b(?:(?:he|she)\s+changed\s+(?:his|her)\s+mind)\b/i, "changed mind = გადაიფიქრა", ""],
        [/\b(?:(?:he|she)\s+kept\s+(?:his|her)\s+word)(?!\s+(?:processor|count|document|choice|list|game)\b)\b/i, "kept word = პირობა შეასრულა", ""],
        [/\b(?:(?:he|she)\s+broke\s+(?:his|her)\s+promise)\b/i, "broke promise = პირობა დაარღვია", ""],
        [/\b(?:at\s+(?:the\s+)?first\s+glance)\b/i, "at first glance = ერთი შეხედვით", ""],
        [/\b(?:in\s+the\s+blink\s+of\s+an\s+eye)\b/i, "in the blink of an eye = თვალის დახამხამებაში", ""],
        [/\b(?:as\s+a\s+matter\s+of\s+fact)\b/i, "as a matter of fact = სინამდვილეში", ""],
        [/\b(?:by\s+the\s+time\s+(?:he|she|they|we|i|you)\s+(?:arrived|returned|came|reached))\b/i, "by the time = იმ დროისთვის, როცა (preserve sequence)", ""],
        [/\b(?:(?:train|trains)\s+of\s+thought)\b/i, "train of thought = აზრთა მსვლელობა", "train"],
        [/\b(?:power\s+(?:went\s+out|cut|outage|failure))\b/i, "power outage = ელექტროენერგიის გათიშვა", "power"],
        [/\b(?:(?:came|come|coming|rose|rise)\s+to\s+power)\b/i, "come to power = ხელისუფლებაში მოსვლა", "power"],
        [/\b(?:(?:a\s+|the\s+)?court\s+of\s+(?:law|appeals?))\b/i, "court of law/appeal = სასამართლო / სააპელაციო სასამართლო", "court"],
        [/\b(?:tennis\s+courts?)\b/i, "tennis court = ჩოგბურთის კორტი", "court"],
        [/\b(?:life\s+sentence)\b/i, "life sentence = უვადო თავისუფლების აღკვეთა", "sentence"],
        [/\b(?:(?:opening|closing|first|last)\s+sentence\s+of\s+(?:the\s+|a\s+|this\s+)?(?:book|paragraph|novel|chapter|letter))\b/i, "sentence of text = წინადადება", "sentence"],
        [/\b(?:free\s+of\s+charge)\b/i, "free of charge = უფასოდ", "charge"],
        [/\b(?:(?:in|took|take|taking)\s+charge\s+of)\b/i, "in charge of = პასუხისმგებელი / ხელმძღვანელობს (match tense)", "charge"],
        [/\b(?:(?:kept|keep|keeping)\s+(?:a\s+|close\s+|a\s+close\s+)?watch\s+on)\b/i, "keep watch on = თვალყურის დევნება", "watch"],
        [/\b(?:(?:right|left)\s+bank\s+of\s+(?:the\s+|a\s+)?river)\b/i, "river bank = მდინარის ნაპირი", "bank"],
        [/\b(?:(?:in|under)\s+(?:the\s+)?light\s+of\s+(?:new|recent|these|this|what|the\s+facts))\b/i, "in light of = გათვალისწინებით", "light"],
    ];

    const EN_TO_KA_CHUNK_RULES = [
        [/\b(?:lost[ \t]+consciousness|fainted)\b/i, "lost consciousness = გონება დაკარგა"],
        [/\b(?:(?:lost|lose)[ \t]+(?:his|her|their)[ \t]+mind)\b/i, "lose one's mind = ჭკუიდან შეიშალოს"],
        [/\b(?:held[ \t]+(?:his|her|their|my)[ \t]+breath)\b/i, "held one's breath = სუნთქვა შეიკრა"],
        [/\b(?:(?:his|her)[ \t]+own)\b/i, "his/her own = თავისი (subject's own); მისი for another person"],
        [/\b(?:(?:told[ \t]+no[ \t]+one|told[ \t]+nobody|did[ \t]+not[ \t]+tell[ \t]+anyone|didn['’]t[ \t]+tell[ \t]+anyone))\b/i, "told no one = არავის უთხრა (past narration)"],
        [/\b(?:no[ \t]+longer)\b/i, "no longer = აღარ"],
        [/\b(?:not[ \t]+yet)\b/i, "not yet = ჯერ არ"],
        [/\b(?:(?:could[ \t]+not|couldn['’]t)[ \t]+(?:see|hear|find|move|reach|speak))\b/i, "could not (inability) = ვერ"],
        [/\b(?:(?:made[ \t]+up[ \t]+(?:his|her|my|their)[ \t]+mind))\b/i, "made up one's mind = გადაწყვიტა"],
        [/\b(?:(?:took|take|taking)[ \t]+(?:it|that|something)[ \t]+for[ \t]+granted)\b/i, "take for granted = თავისთავად ცხადად მიიჩნიო"],
        [/\b(?:(?:caught|catch)[ \t]+sight[ \t]+of)\b/i, "catch sight of = თვალი მოჰკრა"],
        [/\b(?:shrugged[ \t]+(?:his|her|their)[ \t]+shoulders)\b/i, "shrugged = მხრები აიჩეჩა"],
        [/\b(?:justly[ \t]+or[ \t]+not)\b/i, "justly or not = სამართლიანად თუ უსამართლოდ"],
        [/\b(?:information[ \t]+mongers?)\b/i, "information monger = ინფორმაციის გამავრცელებელი (keep tone)"],
        [/\b(?:public[ \t]+opinion)\b/i, "public opinion = საზოგადოებრივი აზრი"],
        [/\b(?:rule[ \t]+of[ \t]+law)\b/i, "rule of law = კანონის უზენაესობა"],
        [/\b(?:civil[ \t]+rights)\b/i, "civil rights = სამოქალაქო უფლებები"],
        [/\b(?:freedom[ \t]+of[ \t]+(?:the[ \t]+)?press)\b/i, "freedom of the press = პრესის თავისუფლება"],
        [/\b(?:checks[ \t]+and[ \t]+balances)\b/i, "checks and balances = ურთიერთშეკავებისა და გაწონასწორების სისტემა"],
        [/\b(?:(?:approved|approve)[ \t]+the[ \t]+loan)\b/i, "approved the loan = სესხი დაამტკიცა"],
        [/\b(?:after[ \t]+the[ \t]+blow(?:[ \t]+to[ \t]+(?:his|her|the)[ \t]+head)?)\b/i, "after the blow (physical) = დარტყმის შემდეგ"],
        [/\bmenial\s+chores?\b/i, 'menial chores = შავ სამუშაოს'],
        [/\buphill\s+(?:fight|battle|struggle)\b/i, 'uphill fight = მძიმე ბრძოლა'],
        [/\b(?:by\s+)?listening\s+first\b/i, 'listening first = უპირველესად მოსმენით'],
        [/\bservant-?leaders?\b/i, 'servant-leader = მსახური-ლიდერი'],
        [/\bnon-?servants?\b/i, 'non-servant = არამსახური'],
        [/\bmust\s+disappear\b/i, 'must disappear = უნდა გავქრე/გაქრეს (optative after უნდა)'],
        [/\bpower\s+law\b/i, 'power law = ხარისხობრივი კანონი (NOT ძალაუფლების კანონი)'],
        [/\bfeedback\s+loops?\b/i, 'feedback loop = უკუკავშირის მარყუჟი'],
        [/\bventure\s+capital\b/i, 'venture capital = ვენჩურული კაპიტალი'],
        [/\bself-?correcting\b/i, 'self-correcting = თვითკორექტირებადი'],
        [/\bprinting\s+press(?:es)?\b/i, 'printing press = საბეჭდი დაზგა'],
        [/\bwitch\s+hunts?\b/i, 'witch hunt = კუდიანებზე ნადირობა'],
        [/\binformation\s+networks?\b/i, 'information network = საინფორმაციო ქსელი'],
        [/\bfictional\s+entit(?:y|ies)\b/i, 'fictional entity = ფიქციური სუბიექტი'],
        [/\beconomies\s+of\s+scale\b/i, 'economies of scale = მასშტაბის ეფექტი'],
        [/\bnetwork\s+effects?\b/i, 'network effect = ქსელური ეფექტი'],
        [/\bcreative\s+monopol(?:y|ies)\b/i, 'creative monopoly = შემოქმედებითი მონოპოლია'],
        [/\bproprietary\s+technology\b/i, 'proprietary technology = უნიკალური ტექნოლოგია'],
        [/\bartificial\s+intelligence\b/i, 'artificial intelligence = ხელოვნური ინტელექტი'],
    ];

    function buildChunkTargetedHints(source, srcLang = 'en', tgtLang = 'ka', opts = {}) {
        const src = String(source || '').trim();
        if (!src) return '';
        const sLang = String(srcLang || 'en').trim().toLowerCase().slice(0, 2);
        const tLang = String(tgtLang || 'ka').trim().toLowerCase().slice(0, 2);
        const options = (opts && typeof opts === 'object') ? opts : {};
        const chapterBrief = options.chapterBrief || options.chapterContext || options.chapter_context || null;
        const bookGlossary = options.bookGlossary || options.book_glossary || null;
        const entityLocks = options.entityLocks || options.entity_locks || null;
        const bookMemoryInst = options.bookMemory || options.book_memory || null;
        const bookId = options.bookId || options.book_id || '';
        const maxHints = Math.max(1, Number(options.maxHints || options.max_hints) || 8);
        const maxChars = Math.max(120, Number(options.maxChars || options.max_chars) || (maxHints > 8 ? maxHints * 68 : 480));

        const locks = [];
        const seenKeys = new Set();

        function addLock(key, hintText) {
            const kNorm = String(key || '').toLowerCase().trim();
            if (!hintText || !kNorm || seenKeys.has(kNorm) || locks.length >= maxHints) return;
            seenKeys.add(kNorm);
            locks.push(hintText);
        }

        if (sLang === 'ka' && tLang === 'en') {
            for (const [pat, exclPat, hint] of KA_PARONYM_CHUNK_RULES) {
                if (pat.test(src) && (!exclPat || !exclPat.test(src))) {
                    const headKey = hint.split('=')[0].split('/')[0].trim();
                    addLock(headKey, hint);
                }
            }
            for (const [pat, reqCtx, guardPat, hint] of KA_CONTEXTUAL_PARONYM_CHUNK_RULES) {
                if (pat.test(src) && reqCtx.test(src) && (!guardPat || !guardPat.test(src))) {
                    const headKey = hint.split('=')[0].split('/')[0].trim();
                    addLock(headKey, hint);
                }
            }
            for (const [pat, hint] of KA_IDIOM_AND_CULTURE_CHUNK_RULES) {
                if (pat.test(src)) {
                    addLock(hint.split('=')[0], hint);
                }
            }
        }

        // Active cross-chapter entity locks (explicit map and/or BookTranslationMemory instance)
        const mergedLocks = Object.create(null);
        if (bookMemoryInst && typeof bookMemoryInst.getEntityLocks === 'function' && bookId) {
            Object.assign(mergedLocks, bookMemoryInst.getEntityLocks(String(bookId), sLang, tLang));
        }
        if (entityLocks && typeof entityLocks === 'object') {
            for (const [k, v] of Object.entries(entityLocks)) {
                if (typeof k === 'string' && typeof v === 'string' && k.trim() && v.trim()) {
                    mergedLocks[k.trim()] = v.trim();
                }
            }
        }
        const lockEntries = Object.entries(mergedLocks).sort((a, b) => (b[0].length - a[0].length) || a[0].localeCompare(b[0]));
        for (const [srcTerm, tgtTerm] of lockEntries) {
            if (sLang === 'en') {
                if (new RegExp(`\\b${escapeRegex(srcTerm)}(?:s|'s|’s)?\\b`, 'i').test(src)) {
                    addLock(srcTerm, `${srcTerm} => ${tgtTerm}`);
                }
            } else {
                const stem = extractKaStem(srcTerm);
                if (stem && new RegExp(`(?<![\\u10A0-\\u10FF])${escapeRegex(stem)}`).test(src)) {
                    addLock(srcTerm, `${srcTerm} => ${tgtTerm}`);
                }
            }
        }

        // Active bookGlossary terms literally appearing in `source`
        if (bookGlossary) {
            const gPairs = normalizeGlossaryPairs(bookGlossary).sort((a, b) => (b[0].length - a[0].length) || a[0].localeCompare(b[0]));
            for (const [enTerm, kaTerm] of gPairs) {
                if (sLang === 'en' && tLang === 'ka') {
                    if (new RegExp(`\\b${escapeRegex(enTerm)}(?:s|'s|’s)?\\b`, 'i').test(src)) {
                        addLock(enTerm, `${enTerm} => ${kaTerm}`);
                    }
                } else if (sLang === 'ka' && tLang === 'en') {
                    const kaToks = kaTerm.match(/[ა-ჰ]{3,}/g) || [];
                    if (kaToks.some(t => src.includes(extractKaStem(t)))) {
                        addLock(kaTerm, `${kaTerm} => ${enTerm}`);
                    }
                }
            }
        }

        // Apply general hints after explicit terms. Do not force one
        // translation across mixed senses in the same paragraph.
        if (sLang === 'en' && tLang === 'ka') {
            const wording = src.replace(/\s+/g, ' ');
            const explicit = new Set(seenKeys);
            for (const [pattern, hint, broader] of KA_PHRASE_HINTS) {
                if (!pattern.test(wording) || (broader && explicit.has(broader))) continue;
                addLock(hint.split('=')[0], hint);
                if (broader) seenKeys.add(broader);
                if (broader === 'no longer') seenKeys.add('could not (inability)');
            }
            for (const [pat, hint] of EN_TO_KA_CHUNK_RULES) {
                if (pat.test(wording)) addLock(hint.split('=')[0], hint);
            }
            for (const [lemma, ka] of localSenses(src)) {
                if (ka) addLock(lemma, lemma + ' => ' + ka);
                else if (countMatches(src, new RegExp('\\b' + lemma + '(?:s|es)?\\b', 'gi')) > 1) seenKeys.add(lemma);
            }
        }

        // Active chapterBrief locked polysemes & nonfiction domain glossary terms literally appearing in `source`
        if (sLang === 'en' && tLang === 'ka' && chapterBrief && typeof chapterBrief === 'object') {
            const domHits = chapterBrief.domainGlossaryHits || chapterBrief.domain_glossary_hits || [];
            for (const pair of domHits.slice(0, 8)) {
                if (!Array.isArray(pair) || pair.length < 2) continue;
                const [enT, kaT] = pair;
                if (enT && kaT && new RegExp(`\\b${escapeRegex(enT)}(?:s|es)?\\b`, 'i').test(src)) {
                    addLock(enT, `${enT} => ${kaT}`);
                }
            }
            for (const poly of (chapterBrief.polysemes || []).slice(0, 8)) {
                if (!poly || !poly.lemma || !poly.ka || poly.contrast) continue;
                const lemma = String(poly.lemma).trim();
                const kaVal = String(poly.ka).trim();
                if (lemma && kaVal && new RegExp(`\\b${escapeRegex(lemma)}(?:s|es)?\\b`, 'i').test(src)) {
                    addLock(lemma, `${lemma} => ${kaVal}`);
                }
            }
        }

        // KA -> EN character gender locks from source text (deduplicated against paronyms like მეფე)
        if (sLang === 'ka' && tLang === 'en') {
            const genders = detectGeorgianCharacterGenders(src);
            for (const [name, pron] of Object.entries(genders)) {
                if (locks.length >= maxHints) break;
                addLock(name, `${name} => ${pron}`);
            }
        }

        if (!locks.length) return '';
        const header = '[Chunk Locks — apply ONLY to matching terms in this chunk]: ';
        const outParts = [];
        let total = header.length;
        for (const item of locks) {
            const addLen = item.length + (outParts.length ? 2 : 0);
            if (total + addLen > maxChars) continue;
            outParts.push(item);
            total += addLen;
        }
        return outParts.length ? (header + outParts.join('; ')) : '';
    }

    // ── Cross-Chapter Browser BookTranslationMemory (LRU, Zero-Backend) ──
    class BookTranslationMemory {
        constructor(maxBooksOrOpts = 64, extraOpts = {}) {
            let maxBooks = 64, maxAnchorsPerBook = 40, maxLocksPerBook = 48;
            if (maxBooksOrOpts && typeof maxBooksOrOpts === 'object') {
                maxBooks = maxBooksOrOpts.maxBooks || maxBooksOrOpts.max_books || 64;
                maxAnchorsPerBook = maxBooksOrOpts.maxAnchorsPerBook || maxBooksOrOpts.max_anchors_per_book || 40;
                maxLocksPerBook = maxBooksOrOpts.maxLocksPerBook || maxBooksOrOpts.max_locks_per_book || 48;
            } else {
                maxBooks = Number(maxBooksOrOpts) || 64;
                if (extraOpts && typeof extraOpts === 'object') {
                    maxAnchorsPerBook = extraOpts.maxAnchorsPerBook || extraOpts.max_anchors_per_book || 40;
                    maxLocksPerBook = extraOpts.maxLocksPerBook || extraOpts.max_locks_per_book || 48;
                }
            }
            this.maxBooks = Math.max(1, Number(maxBooks) || 64);
            this.maxAnchorsPerBook = Math.max(1, Number(maxAnchorsPerBook) || 40);
            this.maxLocksPerBook = Math.max(4, Number(maxLocksPerBook) || 48);
            this._books = new Map();       // bookId -> Array<anchor>
            this._entityLocks = new Map(); // bookId -> Map<dirKey, Object<srcTerm, tgtTerm>>
        }

        static extractTerms(text) {
            const clean = String(text || '').trim();
            const proper = new Set(clean.match(/(?<![A-Za-z])[A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?/g) || []);
            const kaTokens = clean.match(/[\u10A0-\u10FF]{4,}/g) || [];
            const enTokens = (clean.match(/[A-Za-z]{4,}/g) || []).map(w => w.toLowerCase());
            return { proper, terms: new Set([...kaTokens, ...enTokens]) };
        }

        _touchBook(bid) {
            if (this._books.has(bid)) {
                const val = this._books.get(bid);
                this._books.delete(bid);
                this._books.set(bid, val);
            }
            if (this._entityLocks.has(bid)) {
                const lVal = this._entityLocks.get(bid);
                this._entityLocks.delete(bid);
                this._entityLocks.set(bid, lVal);
            }
        }

        _evictIfNeeded() {
            while (this._books.size > this.maxBooks) {
                const oldest = this._books.keys().next().value;
                this._books.delete(oldest);
                this._entityLocks.delete(oldest);
            }
            while (this._entityLocks.size > this.maxBooks) {
                const oldest = this._entityLocks.keys().next().value;
                this._entityLocks.delete(oldest);
                this._books.delete(oldest);
            }
        }

        record(bookId, sourceText, translatedText, optsOrSrcLang = 'en', tgtLang = 'ka', qaScore = 100) {
            let sLang = 'en', tLang = 'ka', score = 100;
            if (optsOrSrcLang && typeof optsOrSrcLang === 'object') {
                sLang = String(optsOrSrcLang.sourceLang || optsOrSrcLang.source_lang || 'en').toLowerCase().slice(0, 2);
                tLang = String(optsOrSrcLang.targetLang || optsOrSrcLang.target_lang || 'ka').toLowerCase().slice(0, 2);
                score = optsOrSrcLang.qaScore !== undefined ? Number(optsOrSrcLang.qaScore) : (optsOrSrcLang.qa_score !== undefined ? Number(optsOrSrcLang.qa_score) : 100);
            } else {
                sLang = String(optsOrSrcLang || 'en').toLowerCase().slice(0, 2);
                tLang = String(tgtLang || 'ka').toLowerCase().slice(0, 2);
                score = Number(qaScore);
            }
            const bid = String(bookId || '').trim();
            const srcClean = String(sourceText || '').replace(/\s+/g, ' ').trim();
            const tgtClean = String(translatedText || '').replace(/\s+/g, ' ').trim();
            if (!bid || !srcClean || !tgtClean || !(score >= 95)) return false;
            if (srcClean.length < 12 || tgtClean.length < 8) return false;

            const { proper, terms } = BookTranslationMemory.extractTerms(srcClean);
            const learnedLocks = extractBilingualEntityLocks(srcClean, tgtClean, sLang, tLang);
            const entry = {
                sourceLang: sLang, source_lang: sLang,
                targetLang: tLang, target_lang: tLang,
                src: srcClean.slice(0, 140),
                tgt: tgtClean.slice(0, 160),
                proper,
                terms,
                qaScore: Math.round(score), qa_score: Math.round(score),
                ts: Date.now(),
            };

            let anchors = this._books.get(bid);
            if (!anchors) {
                anchors = [];
                this._books.set(bid, anchors);
            } else {
                this._touchBook(bid);
            }
            const deduped = anchors.filter(a => a.src !== entry.src);
            deduped.push(entry);
            if (deduped.length > this.maxAnchorsPerBook) {
                deduped.splice(0, deduped.length - this.maxAnchorsPerBook);
            }
            this._books.set(bid, deduped);

            const learnedKeys = Object.keys(learnedLocks);
            if (learnedKeys.length) {
                let dirMap = this._entityLocks.get(bid);
                if (!dirMap) {
                    dirMap = new Map();
                    this._entityLocks.set(bid, dirMap);
                }
                const dirKey = `${sLang}->${tLang}`;
                let pairLocks = dirMap.get(dirKey);
                if (!pairLocks) {
                    pairLocks = Object.create(null);
                    dirMap.set(dirKey, pairLocks);
                }
                // First-write-wins: Chapter 1 canonical spelling stays locked across Chapters 2..118
                for (const srcTerm of learnedKeys) {
                    if (!(srcTerm in pairLocks) && Object.keys(pairLocks).length < this.maxLocksPerBook) {
                        pairLocks[srcTerm] = learnedLocks[srcTerm];
                    }
                }
            }
            this._evictIfNeeded();
            return true;
        }

        recordChapterAnchor(bookId, sourceText, translatedText, optsOrSrcLang = 'en', tgtLang = 'ka', qaScore = 100) {
            return this.record(bookId, sourceText, translatedText, optsOrSrcLang, tgtLang, qaScore);
        }

        setEntityLock(bookId, srcTerm, tgtTerm, { sourceLang = 'en', targetLang = 'ka', force = false } = {}) {
            const bid = String(bookId || '').trim();
            const k = String(srcTerm || '').trim();
            const v = String(tgtTerm || '').trim();
            if (!bid || k.length < 2 || v.length < 2) return false;
            const dirKey = `${String(sourceLang).toLowerCase().slice(0, 2)}->${String(targetLang).toLowerCase().slice(0, 2)}`;
            let dirMap = this._entityLocks.get(bid);
            if (!dirMap) { dirMap = new Map(); this._entityLocks.set(bid, dirMap); }
            let pairLocks = dirMap.get(dirKey);
            if (!pairLocks) { pairLocks = Object.create(null); dirMap.set(dirKey, pairLocks); }
            if (!force && (k in pairLocks)) return false;
            if (!(k in pairLocks) && Object.keys(pairLocks).length >= this.maxLocksPerBook) return false;
            pairLocks[k] = v;
            this._evictIfNeeded();
            return true;
        }

        getEntityLocks(bookId, sourceLang = 'en', targetLang = 'ka') {
            const bid = String(bookId || '').trim();
            if (!bid) return {};
            const dirMap = this._entityLocks.get(bid);
            if (!dirMap) return {};
            this._touchBook(bid);
            const dirKey = `${String(sourceLang || 'en').toLowerCase().slice(0, 2)}->${String(targetLang || 'ka').toLowerCase().slice(0, 2)}`;
            const pairLocks = dirMap.get(dirKey);
            return pairLocks ? { ...pairLocks } : {};
        }

        getAnchors(bookId, sourceLang = null, targetLang = null) {
            const bid = String(bookId || '').trim();
            if (!bid) return [];
            const anchors = this._books.get(bid);
            if (!anchors) return [];
            this._touchBook(bid);
            const sFilter = sourceLang ? String(sourceLang).toLowerCase().slice(0, 2) : null;
            const tFilter = targetLang ? String(targetLang).toLowerCase().slice(0, 2) : null;
            return anchors
                .filter(a => (!sFilter || a.sourceLang === sFilter) && (!tFilter || a.targetLang === tFilter))
                .map(a => ({ ...a }));
        }

        unifyText(bookId, sourceText, translatedText, sourceLang = 'en', targetLang = 'ka') {
            const sLang = String(sourceLang || 'en').toLowerCase().slice(0, 2);
            const tLang = String(targetLang || 'ka').toLowerCase().slice(0, 2);
            let out = String(translatedText || '');
            if (sLang !== 'en' || tLang !== 'ka' || !out || !sourceText) {
                return { text: out, changed: false, appliedTerms: [] };
            }
            const locks = this.getEntityLocks(bookId, sLang, tLang);
            const sorted = Object.entries(locks).sort((a, b) => (b[0].length - a[0].length) || a[0].localeCompare(b[0]));
            const appliedTerms = [];
            for (const [enTerm, kaTerm] of sorted) {
                const res = unifyGeorgianEntityTerm(sourceText, out, enTerm, kaTerm);
                if (res.changed) {
                    out = res.text;
                    appliedTerms.push(enTerm);
                }
            }
            return { text: out, changed: appliedTerms.length > 0, appliedTerms };
        }

        retrieve(bookId, queryText, sourceLang = 'en', targetLang = 'ka', maxAnchors = 3) {
            const bid = String(bookId || '').trim();
            if (!bid || !queryText || maxAnchors <= 0) return [];
            const anchors = this._books.get(bid);
            if (!anchors || !anchors.length) return [];
            this._touchBook(bid);
            const sLang = String(sourceLang || 'en').toLowerCase().slice(0, 2);
            const tLang = String(targetLang || 'ka').toLowerCase().slice(0, 2);
            const qClean = String(queryText).replace(/\s+/g, ' ').trim();
            const { proper: qProper, terms: qTerms } = BookTranslationMemory.extractTerms(qClean);

            const scored = [];
            for (let idx = 0; idx < anchors.length; idx++) {
                const item = anchors[idx];
                if (item.sourceLang !== sLang || item.targetLang !== tLang) continue;
                if (item.src === qClean.slice(0, 140)) continue;
                let properOverlap = 0;
                for (const p of qProper) if (item.proper && item.proper.has(p)) properOverlap++;
                let termOverlap = 0;
                for (const t of qTerms) if (item.terms && item.terms.has(t)) termOverlap++;
                const sc = properOverlap * 4 + termOverlap;
                if (sc > 0) scored.push([sc, idx, item]);
            }
            if (scored.length) {
                scored.sort((a, b) => (b[0] - a[0]) || (b[1] - a[1]));
                return scored.slice(0, maxAnchors).map(t => ({ ...t[2] }));
            }
            const sameDir = anchors.slice().reverse().filter(a => a.sourceLang === sLang && a.targetLang === tLang && a.src !== qClean.slice(0, 140));
            const entityRecent = sameDir.filter(a => a.proper && a.proper.size > 0);
            if (entityRecent.length) return [{ ...entityRecent[0] }];
            return sameDir.length ? [{ ...sameDir[0] }] : [];
        }

        formatPromptHint(bookId, queryText, sourceLang = 'en', targetLang = 'ka', maxAnchors = 3) {
            const hits = this.retrieve(bookId, queryText, sourceLang, targetLang, maxAnchors);
            if (!hits.length) return '';
            const lines = ['[Book Translation Memory — prior verified chapter anchors (keep entities/terms consistent)]:'];
            for (const h of hits) lines.push(`• "${h.src}" -> "${h.tgt}"`);
            return lines.join('\n');
        }

        exportBook(bookId) {
            const bid = String(bookId || '').trim();
            if (!bid) return null;
            const anchors = (this._books.get(bid) || []).map(a => ({
                sourceLang: a.sourceLang, targetLang: a.targetLang,
                src: a.src, tgt: a.tgt,
                proper: Array.from(a.proper || []),
                terms: Array.from(a.terms || []),
                qaScore: a.qaScore, ts: a.ts,
            }));
            const entityLocks = {};
            const dirMap = this._entityLocks.get(bid);
            if (dirMap) {
                for (const [dirKey, pairLocks] of dirMap.entries()) {
                    if (pairLocks && Object.keys(pairLocks).length) entityLocks[dirKey] = { ...pairLocks };
                }
            }
            return { bookId: bid, anchors, entityLocks };
        }

        importBook(bookId, snapshot) {
            const bid = String(bookId || snapshot?.bookId || '').trim();
            if (!bid || !snapshot || typeof snapshot !== 'object') return false;
            if (Array.isArray(snapshot.anchors)) {
                const decoded = snapshot.anchors
                    .filter(a => a && a.src && a.tgt)
                    .slice(-this.maxAnchorsPerBook)
                    .map(a => ({
                        sourceLang: String(a.sourceLang || a.source_lang || 'en').toLowerCase().slice(0, 2),
                        source_lang: String(a.sourceLang || a.source_lang || 'en').toLowerCase().slice(0, 2),
                        targetLang: String(a.targetLang || a.target_lang || 'ka').toLowerCase().slice(0, 2),
                        target_lang: String(a.targetLang || a.target_lang || 'ka').toLowerCase().slice(0, 2),
                        src: String(a.src).slice(0, 140),
                        tgt: String(a.tgt).slice(0, 160),
                        proper: new Set(Array.isArray(a.proper) ? a.proper : []),
                        terms: new Set(Array.isArray(a.terms) ? a.terms : []),
                        qaScore: Number(a.qaScore || a.qa_score || 100),
                        qa_score: Number(a.qaScore || a.qa_score || 100),
                        ts: Number(a.ts || Date.now()),
                    }));
                this._books.set(bid, decoded);
            }
            const rawLocks = snapshot.entityLocks || snapshot.entity_locks;
            if (rawLocks && typeof rawLocks === 'object') {
                const dirMap = new Map();
                for (const [dirKey, termMap] of Object.entries(rawLocks)) {
                    if (!dirKey.includes('->') || !termMap || typeof termMap !== 'object') continue;
                    const cleanMap = Object.create(null);
                    for (const [k, v] of Object.entries(termMap)) {
                        if (typeof k === 'string' && typeof v === 'string' && Object.keys(cleanMap).length < this.maxLocksPerBook) {
                            cleanMap[k] = v;
                        }
                    }
                    dirMap.set(dirKey, cleanMap);
                }
                this._entityLocks.set(bid, dirMap);
            }
            this._evictIfNeeded();
            return true;
        }

        clear(bookId = null) {
            if (bookId === null || bookId === undefined) {
                this._books.clear();
                this._entityLocks.clear();
            } else {
                const bid = String(bookId).trim();
                this._books.delete(bid);
                this._entityLocks.delete(bid);
            }
        }

        stats() {
            let totalAnchors = 0;
            for (const arr of this._books.values()) totalAnchors += arr.length;
            let totalEntityLocks = 0;
            for (const dirMap of this._entityLocks.values()) {
                for (const pairLocks of dirMap.values()) totalEntityLocks += Object.keys(pairLocks).length;
            }
            return {
                books: Math.max(this._books.size, this._entityLocks.size),
                totalAnchors, total_anchors: totalAnchors,
                totalEntityLocks, total_entity_locks: totalEntityLocks,
            };
        }
    }

    function createBookTranslationMemory(maxBooks = 64, opts = {}) {
        return new BookTranslationMemory(maxBooks, opts);
    }

    const defaultBookMemory = createBookTranslationMemory(64);

    return {
        VERSION,
        POLYSEME_LEXICON,
        NONFICTION_DOMAIN_GLOSSARY,
        detectPovAndTense,
        detectDomainAndRegister,
        extractCharactersAndFormality,
        disambiguateChapterPolysemes,
        detectGeorgianCharacterGenders,
        formatChapterContextBrief,
        buildChapterContextBrief,
        buildChunkTargetedHints,
        localSenses,
        extractBilingualEntityLocks,
        unifyGeorgianEntityTerm,
        BookTranslationMemory,
        createBookTranslationMemory,
        bookMemory: defaultBookMemory,
        RollingDiscourseMemory,
        createRollingDiscourseMemory,
        splitChapterBriefAndAnchor,
        auditChapterCohesion,
    };
});
