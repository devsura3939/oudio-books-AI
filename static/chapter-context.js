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
    };

    const DOMAIN_REGISTER_MAP = {
        nautical_maritime: 'literary_atmospheric',
        legal_courtroom: 'formal_legal_dramatic',
        philosophical_literary: 'philosophical_literary',
        leadership_ethics_essay: 'philosophical_essay',
        satirical_scifi: 'satirical_scifi',
        financial_nonfiction: 'analytical_nonfiction',
        medical_science: 'scientific_medical',
        historical_diplomatic: 'historical_diplomatic',
        clockwork_craft: 'literary_historical',
        military_conflict: 'dramatic_historical',
        domestic_drama: 'intimate_domestic_literary',
        literary_narrative: 'literary_narrative',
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
                if (counts[w]) sc += Math.min(4, counts[w]);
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

    function scorePolysemeSense(text, sense, lemma) {
        if (sense.requireTitleCase) {
            const cap = lemma.charAt(0).toUpperCase() + lemma.slice(1);
            const hasCap = new RegExp(`\\b${cap}\\s+[A-Z][a-z]+\\b`).test(text)
                || new RegExp(`\\b[Tt]he\\s+${cap}\\b`).test(text)
                || new RegExp(`\\b${cap}(?:'s|s')\\b`).test(text);
            if (!hasCap) return 0;
        }
        const low = String(text || '').toLowerCase();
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
        const tokens = new Set(low.match(/[a-z]+(?:-[a-z]+)?/g) || []);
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
        for (const [lemma, entry] of Object.entries(POLYSEME_LEXICON)) {
            const occ = countMatches(text, entry.pattern);
            if (!occ) continue;
            const occParas = paragraphs.filter(p => countMatches(p, entry.pattern) > 0);
            const activeParas = occParas.length ? occParas : paragraphs;

            const scored = entry.senses.map(s => {
                const chSc = scorePolysemeSense(fullContext, s, lemma);
                const locSc = activeParas.reduce((sum, p) => sum + scorePolysemeSense(p, s, lemma), 0);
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
                    const lb = scorePolysemeSense(para, best.sense, lemma);
                    const ls = scorePolysemeSense(para, second.sense, lemma);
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
        lines.push('[/Chapter Context Brief]');
        let rendered = lines.join('\n');
        if (rendered.length > maxChars) {
            const endTag = '\n[/Chapter Context Brief]';
            rendered = rendered.slice(0, maxChars - endTag.length).replace(/[ ;,\n]+$/, '') + endTag;
        }
        return rendered;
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
        const characterGenders = {};
        if (src === 'ka') {
            const kaFemaleLex = [
                ['ნინო', 'ნინო'], ['თამარ', 'თამარი'], ['მარიამ', 'მარიამი'], ['ეკა', 'ეკა'],
                ['ანა', 'ანა'], ['ქეთევან', 'ქეთევანი'], ['მაია', 'მაია'], ['ელენე', 'ელენე'],
                ['სოფო', 'სოფო'], ['სოფიო', 'სოფიო'], ['ნათია', 'ნათია'], ['მზია', 'მზია'],
                ['მანანა', 'მანანა'], ['ლალი', 'ლალი'], ['ლია', 'ლია'], ['ნაირა', 'ნაირა'],
                ['სალომე', 'სალომე'], ['თეა', 'თეა'], ['ხათუნა', 'ხათუნა'],
                ['დედა', 'დედა'], ['ბებია', 'ბებია'], ['გოგონა', 'გოგონა'], ['დედოფალ', 'დედოფალი'],
            ];
            const kaMaleLex = [
                ['გიორგი', 'გიორგი'], ['დავით', 'დავითი'], ['ირაკლი', 'ირაკლი'], ['ლევან', 'ლევანი'],
                ['ნიკა', 'ნიკა'], ['ნიკოლოზ', 'ნიკოლოზი'], ['ალექსანდრე', 'ალექსანდრე'], ['ზურაბ', 'ზურაბი'],
                ['თორნიკე', 'თორნიკე'], ['ვახტანგ', 'ვახტანგი'], ['ბექა', 'ბექა'], ['შოთა', 'შოთა'],
                ['ილია', 'ილია'], ['აკაკი', 'აკაკი'], ['ვაჟა', 'ვაჟა'], ['ერეკლე', 'ერეკლე'],
                ['მამა', 'მამა'], ['პაპა', 'პაპა'], ['ბაბუა', 'ბაბუა'], ['მეფე', 'მეფე'], ['ბიჭი', 'ბიჭი'],
            ];
            for (const [stem, label] of kaFemaleLex) {
                if (new RegExp(`(?<![\\u10A0-\\u10FF])${escapeRegex(stem)}[ა-ჰ]*`).test(text)) {
                    characterGenders[label] = 'she/her';
                }
            }
            for (const [stem, label] of kaMaleLex) {
                if (new RegExp(`(?<![\\u10A0-\\u10FF])${escapeRegex(stem)}[ა-ჰ]*`).test(text)) {
                    if (!characterGenders[label]) characterGenders[label] = 'he/him';
                }
            }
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

        const brief = {
            version: VERSION,
            sourceLang: src, source_lang: src,
            targetLang: tgt, target_lang: tgt,
            bookTitle: title, book_title: title,
            ...povInfo,
            ...domInfo,
            ...charInfo,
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

        // 1. Glossary term cohesion
        const glossaryPairs = normalizeGlossaryPairs(bookGlossary);
        for (const [enTerm, kaTerm] of glossaryPairs.slice(0, 20)) {
            const kaTokens = kaTerm.match(/[ა-ჰ]{3,}/g) || [];
            if (!kaTokens.length) continue;
            const kaStems = kaTokens.map(extractKaStem);
            const enRe = new RegExp(`\\b${escapeRegex(enTerm)}\\b`, 'i');
            const usage = {};
            for (let idx = 0; idx < n; idx++) {
                if (!enRe.test(srcParas[idx])) continue;
                const cand = unified[idx];
                if (kaStems.some(st => stemInText(st, cand))) {
                    usage[kaTerm] = (usage[kaTerm] || 0) + 1;
                } else {
                    let autoFixed = false;
                    if (autoUnify && ['the order', 'order'].includes(enTerm.toLowerCase()) && kaTerm.includes('ორდენ') && !/\bleague\b/i.test(srcParas[idx])) {
                        const res = applySwapTable(cand, SAFE_ORDER_SWAPS);
                        if (res.changed) { unified[idx] = res.text; autoFixed = true; autoUnifiedCount++; }
                    } else if (autoUnify && ['the speaker', 'speaker'].includes(enTerm.toLowerCase()) && kaTerm.includes('მომხსენებ') && !/\b(?:radio|audio|loudspeaker)\b/i.test(srcParas[idx])) {
                        const res = applySwapTable(cand, SAFE_SPEAKER_SWAPS);
                        if (res.changed) { unified[idx] = res.text; autoFixed = true; autoUnifiedCount++; }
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

    return {
        VERSION,
        POLYSEME_LEXICON,
        detectPovAndTense,
        detectDomainAndRegister,
        extractCharactersAndFormality,
        disambiguateChapterPolysemes,
        formatChapterContextBrief,
        buildChapterContextBrief,
        RollingDiscourseMemory,
        createRollingDiscourseMemory,
        splitChapterBriefAndAnchor,
        auditChapterCohesion,
    };
});
