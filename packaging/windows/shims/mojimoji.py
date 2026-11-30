import jaconv


def zen_to_han(text, kana=True, digit=True, ascii=True):
    return jaconv.z2h(text, kana=kana, digit=digit, ascii=ascii)


def han_to_zen(text, kana=True, digit=True, ascii=True):
    return jaconv.h2z(text, kana=kana, digit=digit, ascii=ascii)
