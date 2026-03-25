"""Cliente da API Oficial da Shopee Affiliate.

Este módulo possui duas integrações distintas:
- API "partner.shopeemobile.com" (REST) para endpoints legados
- API "open-api.affiliate.shopee.com.br/graphql" (GraphQL) para ofertas de afiliado
"""

import os
import json
import hashlib
import hmac
import time
import requests
import logging
from typing import List, Dict, Optional

logger = logging.getLogger(__name__)

# Desabilita avisos de certificado SSL inválido (como no scraper)
try:
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
except Exception:
    pass


class ShopeeAPIClient:
    """Cliente para API oficial da Shopee Affiliate"""
    
    def __init__(self, partner_id: str = None, partner_key: str = None, shop_id: str = None,
                 app_id: str = None, app_secret: str = None):
        """Inicializa o cliente da API.

        Args:
            partner_id: Partner ID da Shopee (API de seller/REST)
            partner_key: Partner Key da Shopee (API de seller/REST)
            shop_id: Shop ID (opcional, para buscar produtos de loja específica)
            app_id: AppId da Shopee Affiliate Open API (GraphQL)
            app_secret: Secret da Shopee Affiliate Open API (GraphQL)
        """
        self.partner_id = partner_id
        self.partner_key = partner_key
        self.shop_id = shop_id
        self.base_url = "https://partner.shopeemobile.com"

        # Credenciais da Open API (GraphQL). Se não forem passadas
        # explicitamente, tenta ler do ambiente.
        self.app_id = app_id or os.getenv("SHOPEE_APP_ID") or os.getenv("SHOPEE_OPENAPI_APP_ID")
        self.app_secret = app_secret or os.getenv("SHOPEE_APP_SECRET") or os.getenv("SHOPEE_OPENAPI_APP_SECRET")
        self.graphql_url = "https://open-api.affiliate.shopee.com.br/graphql"
        
        logger.info("ShopeeAPIClient inicializado")
    
    def _generate_signature(self, path: str, timestamp: int) -> str:
        """Gera assinatura HMAC para autenticação"""
        if not self.partner_id or not self.partner_key:
            raise ValueError("Partner ID/Key não configurados para chamadas REST da Shopee")
        base_string = f"{self.partner_id}{path}{timestamp}"
        signature = hmac.new(
            self.partner_key.encode(),
            base_string.encode(),
            hashlib.sha256
        ).hexdigest()
        return signature
    
    def _make_request(self, path: str, params: dict = None) -> dict:
        """Faz requisição autenticada para a API"""
        if not self.partner_id or not self.partner_key:
            raise ValueError("Partner ID/Key não configurados para chamadas REST da Shopee")
        timestamp = int(time.time())
        signature = self._generate_signature(path, timestamp)
        
        headers = {
            'Content-Type': 'application/json',
            'Authorization': signature
        }
        
        url_params = {
            'partner_id': self.partner_id,
            'timestamp': timestamp,
            'sign': signature
        }
        
        if params:
            url_params.update(params)
        
        url = f"{self.base_url}{path}"
        
        try:
            # verify=False para contornar problemas de certificado em alguns ambientes Windows
            response = requests.get(
                url,
                params=url_params,
                headers=headers,
                timeout=15,
                verify=False
            )
            response.raise_for_status()
            return response.json()
        except Exception as e:
            logger.error(f"Erro na requisição API: {e}")
            raise

    def _make_graphql_request(self, query: str) -> dict:
        """Envia requisição GraphQL para a Open API de afiliados.

        Usa o esquema de autenticação:
        Authorization: SHA256 Credential={AppId}, Timestamp={Timestamp}, Signature={sha256(AppId+Timestamp+Payload+Secret)}
        """

        if not self.app_id or not self.app_secret:
            raise ValueError(
                "Para usar a Shopee Affiliate Open API, configure SHOPEE_APP_ID "
                "e SHOPEE_APP_SECRET (ou SHOPEE_OPENAPI_APP_ID / SHOPEE_OPENAPI_APP_SECRET) no .env"
            )

        payload = {"query": query}
        # JSON compacto para garantir que a assinatura bata
        payload_json = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)

        timestamp = int(time.time())
        factor = f"{self.app_id}{timestamp}{payload_json}{self.app_secret}"
        signature = hashlib.sha256(factor.encode("utf-8")).hexdigest()

        headers = {
            "Content-Type": "application/json",
            "Authorization": (
                f"SHA256 Credential={self.app_id}, "
                f"Timestamp={timestamp}, "
                f"Signature={signature}"
            ),
        }

        try:
            response = requests.post(
                self.graphql_url,
                data=payload_json.encode("utf-8"),
                headers=headers,
                timeout=15,
                verify=False,
            )
            response.raise_for_status()
            data = response.json()
        except Exception as e:
            logger.error(f"Erro na requisição GraphQL da Shopee Affiliate Open API: {e}")
            raise

        if data.get("errors"):
            logger.error(f"Erros retornados pela Shopee Affiliate Open API: {data['errors']}")
            raise Exception(f"Erro GraphQL: {data['errors']}")

        return data.get("data", {})
    
    def get_product_details(self, item_id: str, shop_id: str = None) -> Dict:
        """
        Busca detalhes de um produto específico
        
        Args:
            item_id: ID do item
            shop_id: ID da loja (usa o padrão se não informado)
        
        Returns:
            Dicionário com detalhes do produto
        """
        shop = shop_id or self.shop_id
        path = "/api/v2/product/get_item_base_info"
        
        params = {
            'item_id_list': item_id,
            'shop_id': shop
        }
        
        data = self._make_request(path, params)
        
        if data.get('error'):
            raise Exception(f"Erro API: {data.get('message')}")
        
        item = data.get('response', {}).get('item_list', [{}])[0]
        
        return {
            'item_id': item.get('item_id'),
            'name': item.get('item_name'),
            'price': item.get('price_info', {}).get('current_price', 0),  # em centavos
            'rating': item.get('item_rating', {}).get('rating_star', 0),
            'stock': item.get('stock_info', {}).get('current_stock', 0),
            'sales': item.get('sales', 0),
            'image_url': item.get('image', {}).get('image_url_list', [None])[0],
            'description': item.get('description', '')
        }
    
    def search_products(self, keyword: str, limit: int = 20, 
                       min_price: int = None, max_price: int = None,
                       min_rating: float = None) -> List[Dict]:
        """
        Busca produtos por palavra-chave
        
        Args:
            keyword: Palavra-chave de busca
            limit: Quantidade de resultados (padrão 20)
            min_price: Preço mínimo em centavos
            max_price: Preço máximo em centavos
            min_rating: Avaliação mínima (0-5)
        
        Returns:
            Lista de produtos
        """
        path = "/api/v2/product/search_item"
        
        params = {
            'keyword': keyword,
            'page_size': limit,
            'offset': 0
        }
        
        if min_price:
            params['price_min'] = min_price
        if max_price:
            params['price_max'] = max_price
        
        data = self._make_request(path, params)
        
        if data.get('error'):
            raise Exception(f"Erro API: {data.get('message')}")
        
        items = data.get('response', {}).get('item', [])
        products = []
        
        for item in items:
            product = {
                'item_id': item.get('itemid'),
                'shop_id': item.get('shopid'),
                'name': item.get('name'),
                'price': item.get('price', 0),
                'rating': item.get('item_rating', {}).get('rating_star', 0),
                'sales': item.get('sold', 0),
                'image_url': item.get('image'),
                'url': f"https://shopee.com.br/product/{item.get('shopid')}/{item.get('itemid')}"
            }
            
            # Filtra por rating se especificado
            if min_rating and product['rating'] < min_rating:
                continue
            
            products.append(product)
        
        logger.info(f"Encontrados {len(products)} produtos para '{keyword}'")
        return products
    
    def get_trending_products(self, category_id: int = None, limit: int = 20) -> List[Dict]:
        """Busca ofertas de produtos via Shopee Affiliate Open API (GraphQL).

        Usa a operação productOfferV2 para obter uma lista de ofertas e
        converte para o formato interno de "products" usado pelo bot.
        """

        # Por enquanto ignoramos category_id e usamos apenas paginação simples.
        page = 1
        limit = max(1, int(limit))

        # Query anônima simples, sem uso de variables (facilita a assinatura).
        query = f"""
{{
  productOfferV2(page: {page}, limit: {limit}) {{
    nodes {{
      itemId
      productName
      imageUrl
      priceMin
      ratingStar
      productLink
      offerLink
      shopId
      shopName
      commissionRate
      sellerCommissionRate
      shopeeCommissionRate
      sales
      priceDiscountRate
    }}
    pageInfo {{
      page
      limit
      hasNextPage
    }}
  }}
}}
"""

        data = self._make_graphql_request(query)

        root = data.get("productOfferV2") or {}
        nodes = root.get("nodes") or []

        products: List[Dict] = []

        for node in nodes:
            # Preço vem como string em moeda local (ex: "45.99").
            price_raw = node.get("priceMin")
            price_cents = 0
            if isinstance(price_raw, (int, float)):
                # Assume valor em unidade de moeda, converte para centavos
                price_cents = int(float(price_raw) * 100)
            elif isinstance(price_raw, str):
                import re
                from decimal import Decimal, InvalidOperation

                cleaned = re.sub(r"[^0-9,\.]", "", price_raw)
                if cleaned:
                    # Remove separador de milhar e usa ponto como decimal
                    cleaned = cleaned.replace(".", "").replace(",", ".")
                    try:
                        price_cents = int(Decimal(cleaned) * 100)
                    except InvalidOperation:
                        price_cents = 0

            rating_raw = node.get("ratingStar")
            try:
                rating = float(rating_raw) if rating_raw is not None else 0.0
            except (TypeError, ValueError):
                rating = 0.0

            products.append({
                "item_id": node.get("itemId"),
                "shop_id": node.get("shopId"),
                "name": node.get("productName"),
                "price": price_cents,
                "rating": rating,
                "sales": node.get("sales", 0),
                "image_url": node.get("imageUrl"),
                "url": node.get("productLink") or node.get("offerLink") or f"https://shopee.com.br/product/{node.get('shopId')}/{node.get('itemId')}"
            })

        logger.info(f"Encontradas {len(products)} ofertas via productOfferV2")
        return products
    
    def get_flash_sale_products(self) -> List[Dict]:
        """
        Busca produtos em promoção flash sale
        
        Returns:
            Lista de produtos em promoção
        """
        path = "/api/v2/flash_sale/get_flash_sale_item"
        
        data = self._make_request(path)
        
        if data.get('error'):
            raise Exception(f"Erro API: {data.get('message')}")
        
        items = data.get('response', {}).get('item', [])
        products = []
        
        for item in items:
            products.append({
                'item_id': item.get('item_id'),
                'name': item.get('item_name'),
                'price': item.get('flash_sale_price', 0),
                'original_price': item.get('price', 0),
                'discount': item.get('discount', 0),
                'stock': item.get('flash_sale_stock', 0),
                'image_url': item.get('image')
            })
        
        logger.info(f"Encontrados {len(products)} produtos em flash sale")
        return products
