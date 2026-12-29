"""Independent, reproducible cross-validation demonstrations on the local tables."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import lru_cache
import warnings
from scipy.linalg import LinAlgWarning

import numpy as np
from sklearn.base import clone
from sklearn.discriminant_analysis import LinearDiscriminantAnalysis,QuadraticDiscriminantAnalysis
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score
from sklearn.model_selection import GroupKFold,StratifiedKFold,TimeSeriesSplit
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier, export_text

from .datasets import table,xy
from .experiments import clean


CASES={
    'ai4i':('AI4I · отказы','01.02 01.07 03.08 03.10 06.02 08.08',
            'Можно ли снизить стоимость диагностики при падении accuracy? Сначала оцените молчание, затем сравните пороги. Тип оборудования кодируется тремя индикаторами. Идентификаторы и признаки видов отказа исключены. Это синтетические данные.'),
    'robot2':('Робот · 2 датчика','01.06 01.08 02.03 05.05',
              'Вычислите число повторов измерений. Для 5-NN и дерева глубины 5 сопоставьте случайное разбиение, группировку одинаковых векторов X и контроль по порядку строк. Ни одна из схем не воспроизводит поездку по новому коридору.'),
    'robot4':('Робот · 4 датчика','01.02 02.03 05.05',
              'Те же наблюдения представлены четырьмя расстояниями. Измените представление, оставив способ контроля и модель прежними.'),
    'robot24':('Робот · 24 датчика','02.01 02.02 05.05 05.08',
               'Проверьте, выигрывает ли kNN от увеличения размерности. Повторите для дерева. Объясните различие в используемых признаках.'),
    'meter':('Расходомер D','01.07 03.11 06.07 06.08 06.09',
             'У прибора 43 признака и 180 наблюдений. Сопоставьте регуляризованные LDA и QDA. Найдите класс с наибольшей долей пропусков.'),
    'iot':('Industrial IoT','01.05 01.06 05.08 08.08',
           'Сначала обучите постоянное правило. Сопоставьте его с лесом на тех же блоках. Укажите, какое значение качества относится к обучению и что можно заключить из проверки.')
}


def _robot_group_splits(X):
    # Unshuffled GroupKFold uses an unstable sort for equally large groups.
    # Shuffle whole groups reproducibly, as distinct from shuffling rows.
    ids=np.unique(X,axis=0,return_inverse=True)[1].reshape(-1)
    return GroupKFold(5,shuffle=True,random_state=42).split(X,groups=ids)


@lru_cache(maxsize=24)
def estimate(name,kind,split,depth):
    x,y=xy(name)
    if name=='ai4i':
        # The three categories are specified by the design of the dataset.
        v=x.pop('Type')
        for category in 'LMH':x[category]=(v==category).astype(float)
    names=list(x.columns)
    unique=len(x.drop_duplicates())
    X=x.to_numpy(dtype=float)
    y=y.to_numpy()
    classes=np.unique(y)
    if name.startswith('robot') and split=='group':
        sets=_robot_group_splits(X)
    elif name.startswith('robot') and split=='time':
        sets=TimeSeriesSplit(5).split(X)
    elif split=='random':
        sets=StratifiedKFold(5,shuffle=True,random_state=42).split(X,y)
    else:raise ValueError('Недоступная схема контроля')
    base={
        'const':DummyClassifier(strategy='most_frequent'),
        'knn':make_pipeline(StandardScaler(),KNeighborsClassifier(5)),
        'tree':DecisionTreeClassifier(max_depth=depth,random_state=42),
        'logit':make_pipeline(StandardScaler(),LogisticRegression(max_iter=1500,random_state=42)),
        'forest':RandomForestClassifier(n_estimators=60,random_state=42,n_jobs=1),
        'lda':make_pipeline(StandardScaler(),LinearDiscriminantAnalysis(solver='lsqr',shrinkage='auto')),
        'qda':make_pipeline(StandardScaler(),QuadraticDiscriminantAnalysis(reg_param=.2))
    }[kind]
    blocks=[]
    low_rank=False
    rules=''
    for i,(tr,va) in enumerate(sets):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always',LinAlgWarning)
            clf=clone(base).fit(X[tr],y[tr])
            low_rank|=any(issubclass(w.category,LinAlgWarning) for w in caught)
            for w in caught:
                if not issubclass(w.category,LinAlgWarning):warnings.warn(w.message,w.category)
        def outputs(idx):
            f=clf.predict_proba(X[idx])[:,1] if name=='ai4i' else clf.predict(X[idx])
            return y[idx],f
        blocks.append((outputs(tr),outputs(va)))
        if i==0 and kind=='tree':
            rules=export_text(clf,feature_names=names,max_depth=3,decimals=4)
    return blocks,classes,unique,rules,low_rank


def compare(name,kind='const',split='random',depth=5,threshold=.5,cost=8):
    if name not in CASES:raise ValueError('Неизвестная выборка')
    depth=max(1,min(10,int(depth)))
    threshold=max(0,min(1,float(threshold)))
    cost=max(1,min(100,int(cost)))
    blocks,classes,unique,rules,low_rank=estimate(name,kind,split,depth)
    rows=[]
    confusion=np.zeros((len(classes),len(classes)),dtype=int)
    for i,parts in enumerate(blocks):
        scores=[]
        for y,p in parts:
            answer=(p>=threshold).astype(int) if name=='ai4i' else p
            scores.append(accuracy_score(y,answer))
        rows.append([i+1,len(parts[0][0]),len(y),*scores,f1_score(y,answer,average='macro',labels=classes,zero_division=0)])
        confusion+=confusion_matrix(y,answer,labels=classes)
    stats=dict(zip(['Обучение','Контроль','Macro-F1'],np.mean(np.array(rows)[:,3:],axis=0)))
    stats['Уникальных строк X']=unique
    if name=='ai4i':
        tn,fp,fn,tp=confusion.ravel()
        data=table(name)
        stats.update({'Recall отказов':tp/(tp+fn),'FP':fp,'FN':fn,'Стоимость':fp+cost*fn,
                      'Расхождений с суммой':int((data.iloc[:,9:].sum(axis=1)!=data.iloc[:,8]).sum()),
                      'Расхождений меток':int((data.iloc[:,9:].any(axis=1)!=data.iloc[:,8]).sum())})
    return clean(dict(metrics=stats,rows=rows,matrix=confusion,classes=classes.tolist(),rules=rules,
                      lowRank=low_rank,source='robot' if name.startswith('robot') else name))


_COUNT = dict(kind='integer', low=0, label='Неотрицательное целое число.')
_ACCURACY = dict(kind='number', low=0, high=1, label='Доля от 0 до 1. Округлите до сотых.')


CASE_QUESTIONS={
    'ai4i':[
        {
            'id':'q1',
            'type':'number',
            'prompt':'Сколько записей в выборке AI4I имеют расхождение между общей меткой отказа и индикатором «хотя бы один вид отказа»?',
            'expected':27,
            'answerSpec':_COUNT,
            'why':'Логическое ИЛИ даёт 27 расхождений. Сумма индикаторов даёт 51. В 24 строках отмечено несколько видов отказа, поэтому сумма превышает единицу.',
        },
        {
            'id':'q2',
            'type':'choice',
            'prompt':'Почему для случайного леса снижение порога тревоги с 0,5 до 0,2 уменьшает стоимость диагностики с 1268 до 701, хотя accuracy снижается?',
            'options':[
                'Один пропуск отказа (FN) стоит в 8 раз дороже ложной тревоги (FP), поэтому рост recall окупает дополнительные ложные тревоги',
                'При снижении порога деревья переобучаются реже и глубина уменьшается',
                'Порог 0,2 отключает стандартное масштабирование и обнуляет все ошибки FN',
            ],
            'expected':0,
            'why':'При цене пропуска 8 выгоднее поймать больше реальных отказов ценой нескольких ложных тревог.',
        },
    ],
    'robot2':[
        {
            'id':'q1',
            'type':'number',
            'prompt':'Сколько уникальных векторов признаков X содержится в наборе «Робот · 2 датчика»?',
            'expected':5177,
            'answerSpec':_COUNT,
            'why':'В наборе 5177 уникальных строк X при общем числе измерений 5456.',
        },
        {
            'id':'q2',
            'type':'choice',
            'prompt':'Сравните 5-NN и дерево глубины 5 на двух датчиках. Почему случайное разбиение может дать более высокую оценку для 5-NN, чем группировка одинаковых X или контроль по порядку строк?',
            'options':[
                'Одинаковые векторы X могут попасть и в обучение, и в контроль. Для ближайших соседей это может упростить прогноз.',
                'При групповом контроле дерево обучается только на одном датчике',
                'Случайное разбиение усредняет больше пяти блоков',
            ],
            'expected':0,
            'why':'У 5-NN средние доли верных ответов равны 0,98662 при случайном разбиении, 0,98553 по группам и 0,95908 по порядку строк. У дерева глубины 5 первые две оценки равны 1. GroupKFold перемешивает группы одинаковых X с random_state=42 и делит их на пять блоков. Одинаковые X не попадают одновременно в обучение и контроль. Порядок строк проверяет перенос на последующие измерения. Разница оценок сама по себе не доказывает утечку.',
        },
    ],
    'robot4':[
        {
            'id':'q1',
            'type':'number',
            'prompt':'Сколько уникальных векторов признаков X в наборе «Робот · 4 датчика»?',
            'expected':5406,
            'answerSpec':_COUNT,
            'why':'При 4 датчиках число уникальных строк X возрастает до 5406.',
        },
        {
            'id':'q2',
            'type':'choice',
            'prompt':'Как меняется качество QDA на контроле при переходе от 2 датчиков к 4 (случайное разбиение)?',
            'options':[
                'Доля верных ответов на контроле растёт с 0,760 до 0,864',
                'QDA выдаёт вырожденную ковариацию (lowRank) и опускается ниже константы',
                'Accuracy падает из-за равенства уникальных строк в обучении и контроле',
            ],
            'expected':0,
            'why':'На одних и тех же случайных стратифицированных блоках QDA получает 0,76027 с двумя датчиками и 0,86437 с четырьмя. Для 5-NN на четырёх датчиках оценка по группам одинаковых X (GroupKFold, shuffle=True, random_state=42) даже немного выше случайной, 0,96590 против 0,96426.',
        },
    ],
    'robot24':[
        {
            'id':'q1',
            'type':'number',
            'prompt':'Какова средняя доля верных ответов 5-NN на 24 датчиках при случайном стратифицированном разбиении на пять блоков? Округлите до сотых.',
            'expected':0.86,
            'answerSpec':_ACCURACY,
            'why':'После стандартизации в каждом обучающем блоке 5-NN даёт на контроле в среднем 0,86033. При округлении до сотых получаем 0,86.',
        },
        {
            'id':'q2',
            'type':'choice',
            'prompt':'Что может объяснить более сильное падение доли верных ответов 5-NN по сравнению со случайным лесом при переходе от 2 к 24 датчикам на тех же случайных стратифицированных блоках?',
            'options':[
                'Менее полезные признаки могут исказить порядок ближайших соседей. Деревья могут выбирать информативные пороги по отдельным датчикам.',
                'kNN в сравнении не стандартизует признаки перед вычислением расстояний',
                'Случайный лес игнорирует схему разбиения и обучается на всех строках',
            ],
            'expected':0,
            'why':'На 24 датчиках 5-NN получает 0,86033, лес — 0,99413. Для проверки гипотезы о роли отдельных датчиков сравните подмножества признаков на одних блоках.',
        },
        {
            'id':'q3',
            'type':'number',
            'prompt':'Теперь выберите разбиение по времени (по порядку строк). Какова средняя доля верных ответов 5-NN на 24 датчиках по пяти контрольным блокам? Округлите до сотых.',
            'expected':0.72,
            'answerSpec':_ACCURACY,
            'why':'При обучении на предшествующих строках и проверке на следующих средняя доля верных ответов равна 0,71991. До сотых это 0,72.',
        },
    ],
    'meter':[
        {
            'id':'q1',
            'type':'choice',
            'prompt':'Почему QDA выводит предупреждение о вырожденности ковариации (lowRank) на наборе «Расходомер D»?',
            'options':[
                'После вычитания среднего внутри каждого класса ранг матрицы признаков меньше 43. Выборочные ковариации до регуляризации вырождены.',
                'LDA и QDA применимы только для задач с двумя классами',
                'В выборке расходомера отсутствуют числовые признаки',
            ],
            'expected':0,
            'why':'В полной таблице по классам 51, 23, 55 и 51 строка. Ранги центрированных матриц равны соответственно 30, 22, 30 и 34. Ранг выборочной ковариации равен рангу центрированной матрицы. Даже при числе строк больше 43 линейная зависимость признаков может сделать ковариацию вырожденной.',
        },
        {
            'id':'q2',
            'type':'choice',
            'prompt':'Какая дискриминантная модель точнее на контрольных блоках «Расходомера D» и как она оценивает ковариацию?',
            'options':[
                'LDA со сжатием (shrinkage="auto") и общей ковариацией: ~0,883 на контроле против ~0,617 у QDA',
                'QDA с добавкой 0,2 всегда превосходит LDA при малом числе наблюдений',
                'Константное правило точнее LDA из-за высокой размерности',
            ],
            'expected':0,
            'why':'LDA использует общую оценку внутриклассовой ковариации с автоматическим сжатием. QDA оценивает отдельную матрицу для каждого класса. На этих блоках преимущество у LDA.',
        },
    ],
    'iot':[
        {
            'id':'q1',
            'type':'number',
            'prompt':'Какую среднюю долю верных ответов на контроле показывает случайный лес (60 деревьев) на наборе Industrial IoT? Округлите до сотых.',
            'expected':0.56,
            'answerSpec':_ACCURACY,
            'why':'На контроле случайный лес получает ровно 0,56 (ниже константного правила 0,609).',
        },
        {
            'id':'q2',
            'type':'choice',
            'prompt':'О чём говорит сочетание accuracy обучения 1,00 и контроля 0,56 у случайного леса (ниже константы 0,609)?',
            'options':[
                'О сильном переобучении: лес запоминает обучающие блоки, но не переносит правило на контроль',
                'О недообучении: 60 деревьев недостаточно для запоминания обучающих данных',
                'Об идеальном обобщении благодаря низкой дисперсии ансамбля',
            ],
            'expected':0,
            'why':'Нулевая ошибка на обучении при провале на контроле — классический признак переобучения на шумных признаках.',
        },
    ],
}


def public_questions():
    out={}
    for name,items in CASE_QUESTIONS.items():
        rows=[]
        for q in items:
            item={'id':q['id'],'type':q['type'],'prompt':q['prompt']}
            if q['type']=='choice':
                item['options']=list(q['options'])
            else:
                item['answerSpec']=q['answerSpec'].copy()
            rows.append(item)
        out[name]=rows
    return out


def check_questions(name,answers):
    if name not in CASES:
        raise ValueError('Неизвестная выборка')
    if not isinstance(answers,dict):
        raise ValueError('Ожидается словарь ответов')
    items=CASE_QUESTIONS[name]
    verdict=[]
    why=[]
    for q in items:
        raw=answers.get(q['id'],'')
        if q['type']=='number':
            try:
                text=str(raw).strip().replace(',','.').replace('−','-')
                if '_' in text:
                    raise ValueError
                val=Decimal(text)
                if q['answerSpec']['kind']=='integer':
                    ok=val.is_finite() and val==q['expected']
                else:
                    ok=(val.is_finite() and 0<=val<=1 and
                        val.quantize(Decimal('0.01'),rounding=ROUND_HALF_UP)==Decimal(str(q['expected'])))
            except (InvalidOperation,TypeError,ValueError):
                ok=False
        else:
            ok=False
            if isinstance(raw,int) and not isinstance(raw,bool):
                ok=(raw==q['expected'])
            else:
                s=str(raw).strip()
                if s.isdigit():
                    ok=(int(s)==q['expected'])
                elif s in q['options']:
                    ok=(q['options'].index(s)==q['expected'])
        verdict.append(bool(ok))
        why.append(q['why'] if ok else 'Проверьте расчёт на вкладке кейсов и пересчитайте ответ.')
    return {'name':name,'verdict':verdict,'why':why,'passed':all(verdict)}
