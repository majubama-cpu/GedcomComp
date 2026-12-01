# -*- coding: utf-8 -*-
"""
prenoms.py — déduction du sexe à partir du prénom, pour les individus dont le PDF
ne dit rien (« né(e) », personnes sans date…).

Deux sources :
  1. les prénoms du fichier lui-même dont le sexe est connu (« né » / « née ») :
     un prénom porté au moins deux fois, et à plus de 90 % par un même sexe, est retenu ;
  2. une liste intégrée de prénoms usuels (français, anglais, quelques autres langues).
Les prénoms épicènes (Claude, Dominique, Camille…) ne donnent jamais de sexe.
"""

import re
import unicodedata
from collections import defaultdict


def _norm(s):
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return s.lower().strip()


def _set(txt):
    return {_norm(x) for x in txt.split()}


EPICENES = _set("""
claude dominique camille alix sacha andrea leslie lesley jessie evelyn hyacinthe modeste
celeste ange lou noa eden charlie sasha jody jodie kim lee marion?
""".replace("?", ""))

MASCULINS = _set("""
jean pierre joseph louis francois antoine jacques michel andre paul henri charles georges
marcel rene roger robert etienne guillaume nicolas philippe alexandre auguste baptiste
benoit bernard christophe clement daniel denis edmond edouard emile eugene felix ferdinand
firmin francis frederic gabriel gaston gerard gilbert gilles guy hippolyte hugues ignace
isidore jules julien laurent leon leonard lucien marc martin mathieu matthieu maurice
maxime noel olivier pascal patrice raymond regis remi remy richard romain sebastien simeon
simon theodore thomas toussaint valentin victor vincent xavier yves adolphe adrien albert
alexis alfred alphonse alfonse amedee ambroise anatole anselme aristide armand arnaud arthur
augustin barthelemy basile benjamin blaise calixte casimir celestin cesaire cesar cyprien
cyrille damien david desire dieudonne edgar elie eloi emmanuel ernest eusebe fabien fernand
florent fortune fulbert germain gregoire gustave hector hilaire honore hubert jerome joachim
josue justin lazare leger leopold lucas luc magloire marius mathias maximilien medard
narcisse octave onesime pacome philibert prosper privat raphael roch rodolphe samuel
sylvain symphorien theophile timothee urbain valere victorin vital zacharie achille aime
alain alban albin amand anicet apollinaire aubin baptistin bertrand bruno cyr didier donat
elzear evariste fabrice fiacre gervais gonzague herve irenee jacob jocelyn jordan leandre
loic lambert marcellin melchior norbert odilon pons quentin rolland roland sauveur seraphin
serge sixte stanislas thibault thibaut ulysse vivien wilfrid yann jeannot guilhem bertin
cosme gaspard balthazar melaine mederic nestor nazaire oscar ovide pancrace patern pelage
pons porphyre raoul regnault reynaud romuald saturnin severin silvain sulpice tiburce
tristan venance vivant yvon abel abraham adam alcide amable ange-marie anthelme antonin
baudouin bonaventure celestin claudius clovis constant constantin crepin cyriaque delphin
desire edme eleonor emilien eugene euloge eustache evrard fleury florentin floribert
fortunat gaetan gauthier gautier geoffroy georget gerald godefroy guerin hilarion
hyppolite isaac jeremie jonas josselin jovite julius justinien ladislas lucien macaire
mamert marcelin marien martial maximin michael modeste?
john james william george henry edward samuel frank frederick walter harry harold peter
michael patrick stephen andrew matthew hugh malcolm donald douglas gordon roy ross wallace
cyril selby alvin edger johnson stewart stuart eric kenneth ronald clarence herbert howard
lawrence norman percy ralph reginald sidney stanley wilfred allan allen archibald bert bob
carl cecil chester clifford dennis earl elmer everett glen harvey herman horace ira jack
jesse joe lewis lloyd luther melvin nathan oliver otto philip ray sam silas willard
elijah ezra levi moses noah solomon gideon jonathan nathaniel zachariah amos caleb seth
tobias alexander anthony arnold bernard bill billy charlie? clyde curtis dale dean edwin
elias elmer emil frederic fred gerald gilbert hiram homer hubert jasper jerome jim joel
josiah julius lester lionel marshall milton morris neil ned nelson owen reuben rufus
russell sylvester tom vernon warren wesley wilbur
giovanni giuseppe antonio francesco luigi carlo pietro paolo giacomo domenico salvatore
mario angelo vincenzo alessandro andrea? juan jose manuel pedro francisco miguel luis
jan jozef stanislaw andrzej piotr wojciech tadeusz kazimierz wladyslaw franciszek
ivan iwan mikhail mikhail nikolai nikolay sergei sergey vladimir boris dmitri dmitry alexei
alexey piotr pavel grigori grigory yakov iakov leib leiba moshe moishe abram aron itzik
yitzchak chaim haim mendel hersch hirsch shlomo zalman wolf
hans heinrich johann friedrich wilhelm karl otto ernst hermann fritz
thierry christian patrick didier eric stephane sebastien kevin jeremy jeremie mickael
florian dylan hugo theo enzo leo tom ethan mathis axel ludovic cedric yannick franck joel
jacky gregory anthony jonathan steve tony dimitri jimmy johnny rudy teddy wilfried yoann
aurelien bastien corentin gael killian mael malo matteo nolan robin yanis jean-claude
jean-pierre jean-luc jean-paul jean-louis jean-marie jean-michel jean-francois jean-marc
jean-jacques jean-baptiste christophe frederic arnaud cyril cyrille damien fabien fabrice
""".replace("?", ""))

FEMININS = _set("""
marie anne jeanne marguerite catherine francoise louise madeleine elisabeth elizabeth agnes
antoinette claudine rose julie josephine victoire therese rosalie melanie virginie philomene
augustine eugenie adele alice berthe blanche cecile celine celina clemence clotilde
delphine elise emilie ernestine estelle eulalie felicie florentine germaine henriette helene
isabelle isabeau juliette justine leonie lucie mathilde marthe odile pauline pelagie rosine
simone suzanne sophie victorine yvonne agathe albertine alexandrine alphonsine amelie angele
angelique apolline baptistine barbe bernadette brigitte caroline charlotte christine claire
colette constance denise desiree dorothee edith elisa eleonore emilienne euphrasie eva eve
fanny felicite fernande gabrielle genevieve georgette gilberte gisele hortense huguette
irene jacqueline jeannette josette jacquette laure leontine lise louisette lucienne
ludivine magdeleine marcelle marianne marine martine maryse monique nathalie nicole noemie
octavie olympe paule pierrette raymonde reine renee rachel sabine seraphine solange sylvie
valentine veronique victoria zelie zoe adrienne aimee andree annette armande aurelie
beatrice benoite clarisse emma esther fleurie florence gertrude isaure jeanine joelle
judith julienne laurence lea lydie marcelline maria mariette michelle micheline odette
perrine philippine regine rosa sidonie toinette ursule valerie vincente gasparde dauphine
antonia protaisie prothesie marie-louise annie francine ginette lucette paulette
josephe francoisette guillemette jacquemine martiale melanie hermine leocadie modestine
celestine ernestine euphemie eulalie fortunee honorine hyacinthe? justine leopoldine
lucile ludovica mariane maximilienne nathalie norberte octavie orelie petronille
reparate rosalie scolastique sebastienne silvie sylvine theodorine ulalie veronique
zephirine alexandrine anastasie appolonie aspasie bathilde benedicte cesarine clementine
cordelie dieudonnee domitille elodie eloise emerance eudoxie eugenie fabienne felicienne
flavie gilette helene jeanne-marie julia leonarde lucrece mathurine
mauricette melanie nanette pascale pascaline pernette philiberte prudence reine-claude
rosette salome suzon theodora
mary sarah margaret ann jane ellen hannah susannah susan ruth gladys alberta flora pearl
rebecca emily martha ethel agnes bella lena winnifred winifred rosella sophia violet
vilot mabel maud mildred nellie olive phyllis lilian lillian dorothy doris isabella lucy
louisa lydia matilda minnie nancy katherine kathleen clara grace harriet laura lois
marjorie muriel norma rita sadie selina stella thelma vera bertha amelia abigail amy
bessie betsy bridget cora della effie eliza elsie hazel hilda ida inez iris ivy lottie
mae may myrtle nora priscilla roxanna ruby sally sylvia tabitha theresa wilhelmina garmel
jemima keziah mercy patience prudence sabrina susanna deborah eleanor elinor joan joanna
johanna judith julia kate katie lizzie maggie mamie mattie molly peggy polly sophronia
anna zofia helena jadwiga katarzyna olga tatiana natalia lioubov liouba liuba lyubov
ludmila lioudmila irina sofia rivka rifka leah lea chana hana feiga sura riva basia
golda malka miriam dvora devorah zelda chaya sima
giovanna giuseppina antonietta francesca luigia carla pietra paola maddalena teresa
carmela concetta rosaria
gretchen johanna friederike wilhelmine margarethe
stephanie marina christiane karine patricia nadege emmanuelle geraldine sybille sybillia
brigitte chantal danielle evelyne ghislaine josiane liliane mireille nadine sylviane
annick carole cathy christelle corinne mylene sabrina sandrine severine alexandra amandine
audrey jennifer jessica magali morgane myriam ophelie vanessa anais chloe ines jade lola
louna maeva oceane romane tiphaine yasmine gaelle solene coralie cindy emeline pascaline
sylvaine laetitia marjorie nadia sonia muriel jocelyne arlette yvette marcelle odette
""".replace("?", ""))

_AMBIGUS = MASCULINS & FEMININS
MASCULINS -= EPICENES | _AMBIGUS
FEMININS -= EPICENES | _AMBIGUS


def name_tokens(given):
    toks = []
    for t in re.split(r"[\s\-]+", given or ""):
        t = _norm(t.strip("\"'()“”.,"))
        if t:
            toks.append(t)
    return toks


def learn(persons):
    """Statistiques prénom -> sexe à partir des individus dont le sexe est connu."""
    stats = defaultdict(lambda: {"M": 0, "F": 0})
    for p in persons:
        if p.sex in ("M", "F"):
            toks = name_tokens(p.given)
            if toks:
                stats[toks[0]][p.sex] += 1
    learned = {}
    for name, c in stats.items():
        n = c["M"] + c["F"]
        if name in EPICENES or n < 2:
            continue
        for sex in ("M", "F"):
            if c[sex] / n >= 0.9:
                learned[name] = sex
    return learned


def guess(given, learned):
    toks = name_tokens(given)
    for t in toks[:2]:                 # « Infant Bob » : on essaie aussi le 2e mot
        if t in EPICENES:
            return None
        if t in learned:
            return learned[t]
        if t in MASCULINS:
            return "M"
        if t in FEMININS:
            return "F"
    return None


def infer_sexes(tree):
    """Complète le sexe des individus « U » d'après leur prénom, puis celui des conjoints,
    et remet maris et épouses à leur place dans les familles. Retourne le nombre de sexes ajoutés."""
    learned = learn(tree.persons)
    added = 0
    for p in tree.persons:
        if p.sex == "U" and p.given and p.given != "Personne masquée":
            s = guess(p.given, learned)
            if s:
                p.sex = s
                added += 1
    # conjoint de sexe inconnu dans un couple dont l'autre membre est connu
    for f in tree.families:
        if f.husb and f.wife:
            a, b = f.husb, f.wife
            if a.sex == "U" and b.sex in ("M", "F"):
                a.sex = "F" if b.sex == "M" else "M"
                added += 1
            elif b.sex == "U" and a.sex in ("M", "F"):
                b.sex = "F" if a.sex == "M" else "M"
                added += 1
    # rôles HUSB / WIFE cohérents avec les sexes
    for f in tree.families:
        h, w = f.husb, f.wife
        if (h and h.sex == "F" and (w is None or w.sex != "F")) or \
           (w and w.sex == "M" and (h is None or h.sex != "M")):
            f.husb, f.wife = w, h
    return added


def is_first_name(word):
    """Le mot est-il un prénom connu (liste intégrée) ?"""
    w = _norm(word.strip("()\"'“”.,"))
    return w in MASCULINS or w in FEMININS or w in EPICENES
