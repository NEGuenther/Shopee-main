import os
import argparse
import csv
import logging
from datetime import datetime
from dotenv import load_dotenv

from shopee_api_client import ShopeeAPIClient
from whatsapp_web_sender import send_message_to_group

load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), ".env"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


def to_float(value, default=0.0):
    try:
        return float(value)
    except Exception:
        return default


def br_price_from_cents(cents):
    try:
        cents = int(round(float(cents)))
    except Exception:
        return ""

    # Ajuste solicitado: desloca a vírgula uma casa para direita (divide por 10 em centavos)
    cents = int(round(cents / 10.0))

    reais = cents // 100
    centavos = cents % 100

    # Formata milhares com ponto e decimais com vírgula
    reais_formatado = f"{reais:,}".replace(",", ".")
    if centavos == 0:
        return f"R$ {reais_formatado}"
    return f"R$ {reais_formatado},{centavos:02d}"


def save_products_csv(products, path):
    if not products:
        logger.warning("Nenhum produto para salvar em CSV")
        return

    fieldnames = [
        "item_id",
        "shop_id",
        "name",
        "price_cents",
        "price",
        "rating",
        "sales",
        "image_url",
        "product_url",
        "description"
    ]

    with open(path, "w", encoding="utf-8-sig", newline="") as csvfile:
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()

        for p in products:
            writer.writerow({
                "item_id": p.get("item_id", ""),
                "shop_id": p.get("shop_id", ""),
                "name": p.get("name", ""),
                "price_cents": p.get("price", ""),
                "price": br_price_from_cents(p.get("price", 0)),
                "rating": p.get("rating", ""),
                "sales": p.get("sales", ""),
                "image_url": p.get("image_url", ""),
                "product_url": p.get("url", ""),
                "description": p.get("description", "")
            })

    logger.info("CSV salvo em: %s", path)


def build_whatsapp_products_message(products, top=10):
    if not products:
        return "Nenhum produto encontrado para enviar."

    sorted_products = sorted(
        products,
        key=lambda item: (to_float(item.get("sales", 0)), to_float(item.get("rating", 0))),
        reverse=True,
    )
    selected = sorted_products[: max(1, int(top))]

    lines = [
        "🔥 Achadinhos Shopee (Casa e Dia a Dia)",
        f"📦 Seleção de {len(selected)} produtos",
        ""
    ]

    for index, product in enumerate(selected, start=1):
        name = (product.get("name") or "Produto sem nome").strip()
        if len(name) > 85:
            name = name[:82] + "..."

        rating = product.get("rating", "-")
        sales = product.get("sales", "-")
        price = br_price_from_cents(product.get("price", 0))
        url = product.get("url") or product.get("product_url") or ""

        lines.extend([
            f"{index}) {name}",
            f"💰 {price} | ⭐ {rating} | 🛒 {sales} vendas",
            f"🔗 {url}",
            ""
        ])

    lines.append("Se quiser mais achadinhos, me chama! 😉")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Exporta produtos da Shopee para CSV")

    parser.add_argument("--keyword", type=str, help="Busca por palavra-chave (search_products)")
    parser.add_argument("--trending", action="store_true", help="Busca trending products (productOfferV2)")
    parser.add_argument("--flash-sale", action="store_true", help="Busca produtos em flash sale")
    parser.add_argument("--limit", type=int, default=20, help="Quantidade de produtos (padrão 20)")
    parser.add_argument("--partner-id", type=str, default=os.getenv("SHOPEE_PARTNER_ID"), help="Shopee Partner ID")
    parser.add_argument("--partner-key", type=str, default=os.getenv("SHOPEE_PARTNER_KEY"), help="Shopee Partner Key")
    parser.add_argument("--app-id", type=str, default=os.getenv("SHOPEE_APP_ID"), help="Shopee OpenAPI App ID")
    parser.add_argument("--app-secret", type=str, default=os.getenv("SHOPEE_APP_SECRET"), help="Shopee OpenAPI App Secret")
    parser.add_argument("--output", type=str, default=f"shopee_products_{datetime.now():%Y%m%d_%H%M%S}.csv", help="Caminho de origem do CSV")
    parser.add_argument("--details", action="store_true", help="Buscar detalhes de cada produto (chamada extra get_product_details)")
    parser.add_argument("--send-whatsapp", action="store_true", help="Envia seleção de produtos para um grupo no WhatsApp")
    parser.add_argument("--whatsapp-group", type=str, default=os.getenv("GROUP_NAME"), help="Nome exato do grupo no WhatsApp")
    parser.add_argument("--whatsapp-use-current-chat", action="store_true", help="Envia para a conversa já aberta no WhatsApp Web")
    parser.add_argument("--whatsapp-top", type=int, default=10, help="Quantidade de produtos no texto enviado")
    parser.add_argument("--whatsapp-session-dir", type=str, default=os.getenv("WHATSAPP_SESSION_DIR", ".whatsapp_session"), help="Diretório da sessão do WhatsApp Web")
    parser.add_argument("--whatsapp-headless", action="store_true", help="Executa navegador sem interface no envio WhatsApp")

    args = parser.parse_args()

    if not args.keyword and not args.trending and not args.flash_sale:
        parser.error("Informe --keyword ou --trending ou --flash-sale")

    client = ShopeeAPIClient(
        partner_id=args.partner_id,
        partner_key=args.partner_key,
        app_id=args.app_id,
        app_secret=args.app_secret,
    )

    products = []

    try:
        if args.keyword:
            logger.info("Buscando produtos por keyword: %s", args.keyword)
            products = client.search_products(keyword=args.keyword, limit=args.limit)

        elif args.trending:
            logger.info("Buscando produtos trending")
            products = client.get_trending_products(limit=args.limit)

        elif args.flash_sale:
            logger.info("Buscando produtos flash sale")
            products = client.get_flash_sale_products()

        if args.details and products:
            if args.trending:
                logger.info("Modo trending já usa GraphQL (productOfferV2). Pulando get_product_details REST.")
            else:
                logger.info("Carregando detalhes de cada produto (pode ser lento)")
                detalhado = []
                for p in products:
                    item_id = p.get("item_id") or p.get("itemid")
                    shop_id = p.get("shop_id") or p.get("shopid")
                    if not item_id or not shop_id:
                        continue
                    try:
                        info = client.get_product_details(item_id=str(item_id), shop_id=str(shop_id))
                        info.update({"url": p.get("url") or p.get("product_url")})
                        detalhado.append(info)
                    except Exception as e:
                        logger.warning("Falha ao buscar detalhes do produto %s/%s: %s", shop_id, item_id, e)
                        p["url"] = p.get("url") or p.get("product_url")
                        detalhado.append(p)
                products = detalhado

        save_products_csv(products, args.output)

        if args.send_whatsapp:
            if not args.whatsapp_use_current_chat and not args.whatsapp_group:
                raise ValueError("Informe --whatsapp-group ou configure GROUP_NAME no .env")

            message = build_whatsapp_products_message(products, top=args.whatsapp_top)
            if args.whatsapp_use_current_chat:
                logger.info("Enviando mensagem para conversa atualmente aberta no WhatsApp")
            else:
                logger.info("Enviando mensagem para grupo WhatsApp: %s", args.whatsapp_group)
            send_message_to_group(
                message=message,
                group_name=None if args.whatsapp_use_current_chat else args.whatsapp_group,
                session_dir=args.whatsapp_session_dir,
                headless=args.whatsapp_headless,
            )
            logger.info("Mensagem enviada para o grupo no WhatsApp")

    except Exception as e:
        logger.error("Erro no processo: %s", e)


if __name__ == "__main__":
    main()
